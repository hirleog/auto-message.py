"""Fila diária: busca no dashboard quem chamar, devolve o resultado e agenda a execução no Windows."""
import dataclasses
import json
import re
import shutil
from pathlib import Path
import subprocess
import sys
import urllib.error
import urllib.request
from datetime import date, datetime, timedelta
from urllib.parse import urlparse

import dados
from dados import Contato, formatar_telefone, pasta_do_programa

TAREFA = "TuduDisparadorFila"
DIAS_ENTRE_CONTATOS = 3
# Mesmos motivos e nomes da API (dash-api, fila-regras.ts), na ordem de prioridade.
MOTIVOS = {
    "combinou_sem_pagar": "Fechado, falta pagar",
    "valor_sem_resposta": "Enviou valor ou horário",
    "pergunta_sem_resposta": "Profissional perguntou",
    "proposta_sem_resposta": "Profissional respondeu",
    "prestador_sem_resposta": "Prestador não respondeu",
    "tutorial_aprovado": "Aprovado: vídeo tutorial",
    "tutorial_cliente": "Cliente novo: vídeo tutorial",
    "documento_recusado": "Documento recusado",
    "documento_pendente": "Documento não enviado",
    "pedido_sem_proposta": "Pedido sem proposta (chamar prestador)",
    "prestador_sem_proposta": "Prestador sem proposta",
    "convite_comunidade": "Convite para a comunidade",
    "cliente_sem_pedido": "Cliente sem pedido",
    "remarketing": "Já contratou: chamar de novo",
}
# Dias de espera antes de a mesma pessoa receber outra mensagem, conforme o motivo da próxima.
# Espelha os intervalos da API (dash-api, fila-regras.ts, LIMITES). Ninguém recebe duas no mesmo dia.
ESPERA_POR_MOTIVO = {
    "tutorial_aprovado": 0, "tutorial_cliente": 0, "documento_recusado": 7, "documento_pendente": 7,
    "pedido_sem_proposta": 1, "prestador_sem_proposta": 7, "convite_comunidade": 3650, "cliente_sem_pedido": 7, "remarketing": 30,
}
# Prioridade dos motivos: o que é conversa parada sai primeiro; reativação, por último e em pouca quantidade.
NIVEIS = {"todos": "Todos os motivos", "urgente": "Urgentes", "normal": "Normais", "baixa": "Baixa prioridade"}
NIVEL_DO_MOTIVO = {
    "combinou_sem_pagar": "urgente", "valor_sem_resposta": "urgente", "pergunta_sem_resposta": "urgente",
    "proposta_sem_resposta": "urgente", "prestador_sem_resposta": "urgente", "pedido_sem_proposta": "urgente",
    "tutorial_aprovado": "normal", "tutorial_cliente": "normal", "documento_recusado": "normal",
    "documento_pendente": "normal",
    "prestador_sem_proposta": "baixa", "convite_comunidade": "baixa", "cliente_sem_pedido": "baixa",
    "remarketing": "baixa",
}
ORDEM_DOS_NIVEIS = ("urgente", "normal", "baixa")
TETO_DIARIO = 60  # mensagens por dia neste número (fila e envio manual somados)
# Agenda sugerida: lotes pequenos ao longo do dia. Somam 60 mensagens, o mesmo do teto diário. Cada lote pega a fila
# inteira em ordem de prioridade, então os urgentes saem antes e o que sobrar do dia vai para os demais, até zerar.
AGENDA_SUGERIDA = [{"hora": h, "nivel": "todos", "max": m} for h, m in (
    ("09:00", 8), ("10:30", 8), ("12:00", 8), ("13:30", 7), ("15:00", 7), ("16:30", 7), ("18:00", 8), ("19:30", 7))]
# Comunidade de prestadores no WhatsApp: o robô posta ali os pedidos novos. Fica desligada até alguém preencher o nome e ligar.
COMUNIDADE = {"nome": "", "link": "https://chat.whatsapp.com/F22bloaK2q23I6bEnB110N", "ligada": False}
PADRAO = {"endereco": "https://dash-api-homolog.use-tudu.com.br", "chave": "", "limite": 50, "motivos": None, "anexos": {},
          "comunidade": COMUNIDADE, "agenda": [], "teto_diario": TETO_DIARIO}


def arquivo_de_configuracao():
    arquivo = pasta_do_programa() / "robo.json"
    if not arquivo.exists():
        arquivo.write_text(json.dumps(PADRAO, indent=2), encoding="utf-8")
    return arquivo


def configuracao() -> dict:
    try:
        cfg = {**PADRAO, **json.loads(arquivo_de_configuracao().read_text(encoding="utf-8-sig"))}
        cfg["limite"] = max(1, int(cfg["limite"]))
        cfg["comunidade"] = {**COMUNIDADE, **(cfg["comunidade"] if isinstance(cfg["comunidade"], dict) else {})}
        cfg["agenda"] = _ler_agenda(cfg["agenda"])
        cfg["teto_diario"] = max(1, int(cfg["teto_diario"]))
        return cfg
    except (ValueError, TypeError):
        raise RuntimeError("O arquivo robo.json está com erro. Corrija ou apague o arquivo.")


def _ler_agenda(bruto) -> list:
    """Linhas {hora, nivel, max} válidas, em ordem de horário. Lixo no arquivo é ignorado."""
    agenda = []
    for linha in bruto if isinstance(bruto, list) else []:
        try:
            hora = datetime.strptime(str(linha["hora"]), "%H:%M").strftime("%H:%M")
            nivel = linha.get("nivel") if linha.get("nivel") in NIVEIS else "todos"
            maximo = int(linha.get("max") or 0)
        except (KeyError, ValueError, TypeError, AttributeError):
            continue
        agenda.append({"hora": hora, "nivel": nivel, "max": max(0, maximo)})
    return sorted(agenda, key=lambda l: l["hora"])


def salvar_agenda(agenda: list, teto: int = None) -> None:
    """Guarda o nível e o máximo de cada horário, e o teto de mensagens por dia."""
    cfg = configuracao()
    cfg["agenda"] = _ler_agenda(agenda)
    if teto is not None:
        cfg["teto_diario"] = max(1, int(teto))
    arquivo_de_configuracao().write_text(json.dumps(cfg, indent=2, ensure_ascii=False), encoding="utf-8")


def linha_da_agenda(agora: datetime, agenda: list):
    """A linha da agenda que vale agora: a do último horário que já começou. None se não há agenda ou é cedo demais."""
    hora = f"{agora:%H:%M}"
    ja_comecou = [l for l in agenda if l["hora"] <= hora]
    return ja_comecou[-1] if ja_comecou else None


def nivel_do_motivo(situacao: str) -> str:
    return NIVEL_DO_MOTIVO.get(situacao, "normal")


def filtrar_por_nivel(contatos: list, nivel: str) -> list:
    return list(contatos) if nivel in (None, "todos") else [c for c in contatos if nivel_do_motivo(c.situacao) == nivel]


def ordenar_por_prioridade(contatos: list) -> list:
    """Urgentes primeiro; dentro de cada nível, a ordem em que o servidor mandou."""
    return sorted(contatos, key=lambda c: ORDEM_DOS_NIVEIS.index(nivel_do_motivo(c.situacao))
                  if nivel_do_motivo(c.situacao) in ORDEM_DOS_NIVEIS else 1)


def salvar_comunidade(nome: str, link: str, ligada: bool) -> None:
    cfg = configuracao()
    cfg["comunidade"] = {"nome": nome.strip(), "link": link.strip(), "ligada": bool(ligada)}
    arquivo_de_configuracao().write_text(json.dumps(cfg, indent=2, ensure_ascii=False), encoding="utf-8")


def comunidade_pronta(cfg: dict = None) -> bool:
    com = (cfg or configuracao())["comunidade"]
    return bool(com["ligada"] and com["nome"].strip())


def buscar_comunidade(cfg: dict):
    """Pedidos novos que ainda não foram para a comunidade: [{"id_pedido", "mensagem"}]. None se o servidor não liberou."""
    resposta = _chamar(cfg, "/robo/fila-ativacao/comunidade")
    if not resposta.get("ligada") or int(resposta.get("versao") or 1) < 3:  # servidor antigo ainda manda pedido velho
        return None
    return [{**i, "mensagem": link_do_site(i["mensagem"])} for i in resposta.get("itens", []) if i.get("id_pedido") and i.get("mensagem")]


def devolver_comunidade(cfg: dict, id_pedido: str, status: str) -> None:
    _chamar(cfg, "/robo/fila-ativacao/comunidade/resultado", {"itens": [{"id_pedido": str(id_pedido), "status": status}]})


def salvar_motivos(motivos):
    """Motivos que o envio automático manda. None significa todos, inclusive os que forem criados depois."""
    cfg = configuracao()
    cfg["motivos"] = motivos
    arquivo_de_configuracao().write_text(json.dumps(cfg, indent=2, ensure_ascii=False), encoding="utf-8")


def salvar_anexo(situacoes: list, caminho) -> None:
    """Liga um arquivo aos motivos (ou tira, com caminho None). A cópia fica em midias, para o envio agendado achar."""
    cfg = configuracao()
    anexos = dict(cfg.get("anexos") or {})
    if caminho:
        origem = Path(caminho)
        # O prefixo evita que um arquivo do usuário sobrescreva os vídeos de tutorial.
        nome = origem.name if origem.name.startswith("anexo-") else f"anexo-{origem.name}"
        destino = dados.arquivo_de_midia(nome)
        destino.parent.mkdir(parents=True, exist_ok=True)
        if origem.resolve() != destino.resolve():
            shutil.copy2(origem, destino)
        anexos.update({s: nome for s in situacoes})
    else:
        for situacao in situacoes:
            anexos.pop(situacao, None)
    cfg["anexos"] = anexos
    arquivo_de_configuracao().write_text(json.dumps(cfg, indent=2, ensure_ascii=False), encoding="utf-8")


def com_anexo(contato, anexos: dict):
    """O arquivo escolhido para o motivo vale no lugar do que veio na fila."""
    nome = anexos.get(contato.situacao)
    return dataclasses.replace(contato, anexo=nome) if nome else contato


def libera_em(motivo: str, ultimo: datetime) -> datetime:
    """Quando quem recebeu algo em "ultimo" pode receber este motivo."""
    amanha = datetime.combine(ultimo.date() + timedelta(days=1), datetime.min.time())
    return max(ultimo + timedelta(days=ESPERA_POR_MOTIVO.get(motivo, DIAS_ENTRE_CONTATOS)), amanha)


def bloqueios(contatos: list, recebidos: list, agora: datetime) -> tuple:
    """Travas contra repetição, a partir do histórico deste computador.

    Devolve ({índice do contato: quando libera}, {motivo: (liberados, aguardando, próxima liberação)}).
    "Aguardando" junta quem está na fila travado e quem já saiu dela por ter recebido o motivo há pouco."""
    ultimo, por_motivo = {}, {}
    for numero, envio, quando in recebidos:
        ultimo[numero] = max(quando, ultimo.get(numero, quando))
        if envio.startswith("fila "):
            chave = (envio[5:], numero)
            por_motivo[chave] = max(quando, por_motivo.get(chave, quando))
    travados, liberados, espera = {}, {}, {}
    for i, c in enumerate(contatos):
        quando = libera_em(c.situacao, ultimo[c.numero]) if c.numero in ultimo else None
        if quando and quando > agora:
            travados[i] = quando
            espera.setdefault(c.situacao, {})[c.numero] = quando
        else:
            liberados[c.situacao] = liberados.get(c.situacao, 0) + 1
    for (motivo, numero), enviado in por_motivo.items():
        quando = libera_em(motivo, enviado)
        if quando > agora:
            espera.setdefault(motivo, {}).setdefault(numero, quando)
    resumo = {}
    for motivo in MOTIVOS:
        presos = espera.get(motivo, {})
        resumo[motivo] = (liberados.get(motivo, 0), len(presos), min(presos.values()) if presos else None)
    return travados, resumo


def prazo(quando: datetime, agora: datetime) -> str:
    dias = (quando.date() - agora.date()).days
    if dias <= 0:
        return f"libera às {quando:%H:%M}"
    return "libera amanhã" if dias == 1 else f"libera em {dias} dias"


def filtrar_por_motivo(contatos: list, motivos) -> list:
    return list(contatos) if motivos is None else [c for c in contatos if c.situacao in motivos]


def estado_da_chave() -> str:
    """'salva', 'falta' ou 'erro' (robo.json mal escrito). Não diz se o servidor aceita a chave."""
    try:
        return "salva" if str(configuracao()["chave"]).strip() else "falta"
    except (RuntimeError, OSError):
        return "erro"


ATE_QUE_HORAS_COMUNIDADE = 22  # o grupo vai até mais tarde que as mensagens individuais


# Nacionais e os de São Paulo, como (dia, mês). Carnaval e Corpus Christi são ponto facultativo e não entram.
# A dash-api (comunidade-regras.ts) tem a mesma lista.
FERIADOS_FIXOS = {(1, 1), (25, 1), (21, 4), (1, 5), (9, 7), (7, 9), (12, 10), (2, 11), (15, 11), (20, 11), (25, 12)}


def _pascoa(ano: int) -> date:
    a, b, c = ano % 19, ano // 100, ano % 100
    h = (19 * a + b - b // 4 - (b - (b + 8) // 25 + 1) // 3 + 15) % 30
    l = (32 + 2 * (b % 4) + 2 * (c // 4) - h - c % 4) % 7
    m = (a + 11 * h + 22 * l) // 451
    mes, dia = divmod(h + l - 7 * m + 114, 31)
    return date(ano, mes, dia + 1)


def feriado(dia: date) -> bool:
    """Feriado não tem disparo nenhum, nem na fila nem na comunidade. Inclui a Sexta-feira Santa."""
    return (dia.day, dia.month) in FERIADOS_FIXOS or dia == _pascoa(dia.year) - timedelta(days=2)


def dentro_do_horario(agora: datetime = None, ate: int = 20) -> bool:
    """Segunda a sábado, das 8h às 20h (a comunidade passa o seu próprio limite), nunca em feriado."""
    agora = agora or datetime.now()
    return agora.weekday() != 6 and not feriado(agora.date()) and 8 <= agora.hour < ate


def _chamar(cfg: dict, caminho: str, corpo: dict = None, espera: int = 60) -> dict:
    endereco = str(cfg["endereco"]).rstrip("/")
    partes = urlparse(endereco)
    if partes.scheme != "https" and partes.hostname not in ("localhost", "127.0.0.1"):
        raise RuntimeError("O endereço no robo.json precisa começar com https://")
    if not cfg["chave"]:
        raise RuntimeError('Falta a chave do robô. Clique em "Configurar acesso" e preencha "chave".')
    pedido = urllib.request.Request(
        endereco + caminho,
        data=None if corpo is None else json.dumps(corpo).encode("utf-8"),
        headers={"x-robo-chave": cfg["chave"], "Content-Type": "application/json", "User-Agent": "TuduDisparador"},
    )
    try:
        with urllib.request.urlopen(pedido, timeout=espera) as resposta:
            return json.loads(resposta.read().decode("utf-8"))
    except urllib.error.HTTPError as erro:
        motivo = {401: "a chave foi recusada ou não está configurada no servidor",
                  404: "a fila ainda não foi publicada neste endereço"}.get(erro.code, f"erro {erro.code}")
        raise RuntimeError(f"Não consegui falar com o dashboard: {motivo}.")
    except (urllib.error.URLError, TimeoutError, ValueError) as erro:
        raise RuntimeError(f"Não consegui falar com o dashboard: {getattr(erro, 'reason', erro)}")


_LINK_RASTREADO = re.compile(r"https://(?!link\.use-tudu\.com\.br/)[^\s/]+(?=/r/(?:[cp][0-9a-z]+-[a-z]{2}|g\d+))")
_SITE = "https://use-tudu.com.br"


def link_do_site(mensagem: str) -> str:
    """Quem recebe precisa ver um endereço da Tudü, não o da API. O caminho /r/ fica: é por ele que o clique é contado.
    link.use-tudu.com.br passa como está: o app não captura esse endereço, então o clique chega ao servidor."""
    return _LINK_RASTREADO.sub(_SITE, mensagem)


def buscar(cfg: dict) -> tuple:
    """Devolve os contatos e se o servidor está em modo de teste (sem intervalo entre avisos)."""
    contatos = []
    resposta = _chamar(cfg, "/robo/fila-ativacao")
    for i in resposta["itens"]:
        numero = formatar_telefone(i["telefone"])
        # Servidor antigo ainda manda "pedido sem proposta" para o cliente; quem deve receber esse aviso é o prestador.
        if i["situacao"] == "pedido_sem_proposta" and i["publico"] == "cliente":
            continue
        if numero and i["mensagem"]:
            contatos.append(Contato(i.get("nome") or "", numero, link_do_site(i["mensagem"]), i["publico"], i["situacao"],
                                    str(i.get("id_pedido") or ""), str(i.get("pessoa_id") or ""), i.get("rotulo") or "", anexo=i.get("anexo") or "",
                                    contexto=i.get("contexto") or ""))
    return contatos, bool(resposta.get("modo_teste"))


def devolver(cfg: dict, contato: Contato, status: str):
    _chamar(cfg, "/robo/fila-ativacao/resultado", {"itens": [{
        "publico": contato.publico, "telefone": contato.numero, "situacao": contato.situacao,
        "id_pedido": contato.pedido or None, "pessoa_id": int(contato.pessoa) if contato.pessoa.isdigit() else None,
        "status": status,
    }]})


# ---------------------------------------------------------------- agendamento

def _schtasks(*argumentos):
    resultado = subprocess.run(["schtasks", *argumentos], capture_output=True, text=True, errors="replace",
                               creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    if resultado.returncode != 0:
        raise RuntimeError((resultado.stderr or resultado.stdout).strip() or "O Windows recusou o agendamento.")


def _validar_horario(horario: str) -> str:
    try:
        datetime.strptime(horario, "%H:%M")
    except ValueError:
        raise RuntimeError(f'Horário "{horario}" inválido. Use o formato 09:00.')
    horario = horario.zfill(5)
    if not 8 <= int(horario[:2]) < 20:
        raise RuntimeError(f"Escolha horários entre 08:00 e 19:59 ({horario} está fora).")
    return horario


def _nome_da_tarefa(posicao: int, horario: str) -> str:
    """O primeiro horário mantém o nome antigo da tarefa; os demais levam o horário no nome."""
    return TAREFA if posicao == 0 else f"{TAREFA}-{horario.replace(':', '')}"


def _tarefas_existentes() -> list:
    """Nomes das tarefas do robô no Windows (a principal e as dos horários extras)."""
    resultado = subprocess.run(["schtasks", "/Query", "/FO", "CSV", "/NH"], capture_output=True, text=True,
                               errors="replace", creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    nomes = []
    for linha in (resultado.stdout or "").splitlines():
        nome = linha.split('","')[0].strip('"').lstrip("\\")
        if (nome == TAREFA or re.fullmatch(re.escape(TAREFA) + r"-\d{4}", nome)) and nome not in nomes:
            nomes.append(nome)
    return nomes


def agendar_varios(horarios: list):
    """Cria uma tarefa diária do Windows por horário (todas abrem este programa em modo automático).
    O que não estiver na lista é removido: a lista passada é a agenda inteira."""
    horarios = sorted({_validar_horario(h.strip()) for h in horarios if h and h.strip()})
    if not horarios:
        raise RuntimeError("Informe ao menos um horário.")
    if len(horarios) > 12:
        raise RuntimeError("No máximo 12 horários por dia.")
    if not getattr(sys, "frozen", False):
        raise RuntimeError("O agendamento só funciona no TuduDisparador.exe.")
    if not horarios_agendados():  # o histórico só cobra dias a partir do primeiro agendamento
        cfg = configuracao()
        cfg["agendado_desde"] = f"{datetime.now():%Y-%m-%d}"
        arquivo_de_configuracao().write_text(json.dumps(cfg, indent=2, ensure_ascii=False), encoding="utf-8")
    novos = {_nome_da_tarefa(i, h): h for i, h in enumerate(horarios)}
    for nome in _tarefas_existentes():
        if nome not in novos:
            _schtasks("/Delete", "/F", "/TN", nome)
    for nome, horario in novos.items():
        _schtasks("/Create", "/F", "/SC", "DAILY", "/TN", nome, "/ST", horario,
                  "/TR", f'"{sys.executable}" --fila-do-dia')


def agendar(horario: str):
    """Um horário só (atalho de agendar_varios)."""
    agendar_varios([horario])


def _horario_da_tarefa(nome: str) -> str:
    resultado = subprocess.run(["schtasks", "/Query", "/TN", nome, "/XML"], capture_output=True, text=True,
                               errors="replace", creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    achou = re.search(r"<StartBoundary>[^T]+T(\d\d:\d\d)", resultado.stdout or "")
    return achou.group(1) if resultado.returncode == 0 and achou else ""


def horarios_agendados() -> list:
    """Todos os horários diários agendados no Windows, em ordem."""
    return sorted(h for h in (_horario_da_tarefa(n) for n in _tarefas_existentes()) if h)


def horario_agendado() -> str:
    """O primeiro horário agendado, ou vazio se não houver."""
    return (horarios_agendados() or [""])[0]


# ------------------------------------------------------------ histórico dos envios automáticos

RESULTADOS_DA_EXECUCAO = {
    "ok": "✔ Enviou tudo", "parcial": "⚠ Enviou parte", "falhou": "✖ Falhou", "nada": "✔ Nada a enviar",
    "fora_do_horario": "⚠ Fora do horário", "erro": "✖ Erro", "em_andamento": "… Em andamento",
    "interrompido": "✖ Interrompido", "nao_rodou": "✖ Não rodou", "aguardando": "⏳ Aguardando",
}
RESULTADOS_BONS = {"ok", "nada"}


def _arquivo_de_execucoes() -> Path:
    return pasta_do_programa() / "registros" / "execucoes.json"


def _ler_execucoes() -> list:
    try:
        return json.loads(_arquivo_de_execucoes().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []


def _gravar_execucoes(lista: list) -> None:
    arquivo = _arquivo_de_execucoes()
    arquivo.parent.mkdir(exist_ok=True)
    arquivo.write_text(json.dumps(lista[-400:], ensure_ascii=False, indent=1), encoding="utf-8")


def iniciar_execucao() -> str:
    """Anota que o envio automático começou: se o programa morrer no meio, o histórico mostra 'Interrompido'."""
    agora = datetime.now()
    lista = _ler_execucoes()
    lista.append({"id": agora.isoformat(timespec="seconds"), "dia": f"{agora:%Y-%m-%d}", "hora": f"{agora:%H:%M}",
                  "resultado": "em_andamento", "enviados": 0, "conferir": 0, "falhas": 0, "detalhe": ""})
    _gravar_execucoes(lista)
    return lista[-1]["id"]


def finalizar_execucao(identificador, resultado: str, enviados=0, conferir=0, falhas=0, detalhe="") -> None:
    lista = _ler_execucoes()
    for e in lista:
        if e["id"] == identificador:
            e.update(resultado=resultado, enviados=enviados, conferir=conferir, falhas=falhas, detalhe=detalhe[:200])
    _gravar_execucoes(lista)


def historico_das_execucoes(agora: datetime, horario, dias: int = 21) -> list:
    """Uma linha por execução (mais recente primeiro). Horário agendado sem execução vira 'Não rodou'.
    `horario` pode ser um horário ou uma lista deles: cada horário do dia é cobrado separadamente."""
    horarios = sorted([horario] if isinstance(horario, str) and horario else (horario or []))
    lista = _ler_execucoes()
    por_dia = {}
    for e in lista:
        por_dia.setdefault(e["dia"], []).append(e)
    try:
        desde = configuracao().get("agendado_desde") or min(por_dia, default=f"{agora:%Y-%m-%d}")
    except RuntimeError:
        desde = min(por_dia, default=f"{agora:%Y-%m-%d}")
    linhas = []
    for atras in range(dias):
        dia = agora.date() - timedelta(days=atras)
        chave = f"{dia:%Y-%m-%d}"
        rodadas = por_dia.get(chave, [])
        for e in sorted(rodadas, key=lambda x: x["id"], reverse=True):
            resultado = e["resultado"]
            if resultado == "em_andamento" and (chave != f"{agora:%Y-%m-%d}" or
                                                 (agora - datetime.fromisoformat(e["id"])).total_seconds() > 4 * 3600):
                resultado = "interrompido"
            linhas.append({**e, "resultado": resultado})
        if chave < desde or dia.weekday() == 6 or feriado(dia):
            continue
        for i, h in enumerate(horarios):
            proximo = horarios[i + 1] if i + 1 < len(horarios) else "99:99"
            if any((i == 0 or h <= e["hora"]) and e["hora"] < proximo for e in rodadas):
                continue  # algo rodou a partir deste horário (e antes do seguinte)
            previsto = datetime.combine(dia, datetime.strptime(h, "%H:%M").time())
            if agora < previsto + timedelta(minutes=10):
                if agora < previsto:
                    linhas.append({"dia": chave, "hora": h, "resultado": "aguardando", "enviados": 0, "conferir": 0,
                                   "falhas": 0, "detalhe": ""})
                continue
            linhas.append({"dia": chave, "hora": h, "resultado": "nao_rodou", "enviados": 0, "conferir": 0,
                           "falhas": 0, "detalhe": "O Windows não abriu o programa neste horário."})
    return linhas


CAMPOS_DA_EXECUCAO = ("dia", "hora", "resultado", "enviados", "conferir", "falhas", "detalhe")


def avisar_execucao(identificador: str) -> None:
    """Manda ao dashboard o estado de uma execução. Repetir é seguro: o servidor atualiza pelo id."""
    for e in _ler_execucoes():
        if e["id"] == identificador:
            _chamar(configuracao(), "/robo/fila-ativacao/execucao", {"id": e["id"], **{c: e[c] for c in CAMPOS_DA_EXECUCAO}},
                    espera=20)


def sincronizar_com_o_dashboard() -> None:
    """Horário agendado e execuções recentes, para o painel mostrar o histórico e avisar o dia que não rodou."""
    cfg = configuracao()
    horario = horario_agendado()  # o painel guarda só o primeiro horário
    if horario and not cfg.get("agendado_desde"):
        cfg["agendado_desde"] = f"{datetime.now():%Y-%m-%d}"
        arquivo_de_configuracao().write_text(json.dumps(cfg, indent=2, ensure_ascii=False), encoding="utf-8")
    _chamar(cfg, "/robo/fila-ativacao/agendamento",
            {"horario": horario or None, "desde": cfg.get("agendado_desde")}, espera=20)
    for e in _ler_execucoes()[-30:]:
        avisar_execucao(e["id"])


# A cada 10 minutos, das 8h às 22h, uma tarefa à parte confere se há pedido novo para a comunidade.
TAREFA_COMUNIDADE = "TuduComunidade"


def agendar_comunidade() -> None:
    if not getattr(sys, "frozen", False):
        raise RuntimeError("O agendamento só funciona no TuduDisparador.exe.")
    _schtasks("/Create", "/F", "/SC", "DAILY", "/TN", TAREFA_COMUNIDADE, "/ST", "08:00", "/RI", "10", "/DU", "13:59",
              "/TR", f'"{sys.executable}" --comunidade')


def comunidade_agendada() -> bool:
    try:
        _schtasks("/Query", "/TN", TAREFA_COMUNIDADE)
        return True
    except (RuntimeError, OSError):
        return False


def cancelar_comunidade() -> None:
    if comunidade_agendada():
        _schtasks("/Delete", "/F", "/TN", TAREFA_COMUNIDADE)


def ha_pedido_para_a_comunidade() -> bool:
    """Pergunta antes de abrir qualquer janela: sem pedido novo, a tarefa termina sem aparecer na tela."""
    try:
        cfg = configuracao()
        return dentro_do_horario(ate=ATE_QUE_HORAS_COMUNIDADE) and comunidade_pronta(cfg) and bool(buscar_comunidade(cfg))
    except Exception:
        return False


def cancelar_agendamento():
    """Remove a tarefa principal e as dos horários extras."""
    for nome in _tarefas_existentes() or [TAREFA]:
        _schtasks("/Delete", "/F", "/TN", nome)


# ---------------------------------------------------------------- uma execução por vez

_trava = None


def ja_tem_outro_aberto() -> bool:
    """True se outro TuduDisparador já está aberto. Dois envios ao mesmo tempo brigariam pelo mesmo Chrome."""
    global _trava
    if sys.platform != "win32":
        return False
    import ctypes
    _trava = ctypes.windll.kernel32.CreateMutexW(None, False, "Local\\TuduDisparadorUnico")
    ocupado = ctypes.windll.kernel32.GetLastError() == 183  # ERROR_ALREADY_EXISTS
    if ocupado:  # solta a referência, senão a trava continuaria existindo por nossa causa enquanto esperamos
        ctypes.windll.kernel32.CloseHandle(_trava)
    return ocupado
