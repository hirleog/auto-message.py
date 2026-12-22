"""Planilha, telefones, modelos de mensagem e histórico de envios."""
import csv
import io
import json
import os
import random
import re
import sys
import unicodedata
from dataclasses import dataclass
from datetime import datetime, timedelta
from pathlib import Path


def pasta_do_programa() -> Path:
    """Pasta do .exe (ou do código, em desenvolvimento). Aqui ficam modelos e registros."""
    if getattr(sys, "frozen", False):
        return Path(sys.executable).parent
    return Path(__file__).parent


def recurso(nome: str) -> Path:
    """Arquivo embutido no executável (logo, ícone)."""
    base = Path(getattr(sys, "_MEIPASS", Path(__file__).parent))
    return base / "assets" / nome


def pasta_de_sessao() -> Path:
    """Perfil do Chrome com o login do WhatsApp. Fica fora da pasta do programa
    para não ir junto quando o executável é copiado para outro computador."""
    raiz = Path(os.environ.get("LOCALAPPDATA", str(Path.home())))
    return raiz / "TuduDisparador" / "chrome"


# ---------------------------------------------------------------- pausas

PAUSA_MINIMA, PAUSA_MAXIMA = 10, 30  # segundos entre um contato e outro
PAUSA_COMUM = 17  # os valores perto daqui saem mais vezes, como numa pessoa enviando à mão


def proxima_pausa(anteriores=()) -> float:
    """Pausa sorteada, nunca parecida com as últimas usadas."""
    for _ in range(50):
        pausa = round(random.triangular(PAUSA_MINIMA, PAUSA_MAXIMA, PAUSA_COMUM), 1)
        if all(abs(pausa - outra) >= 2 for outra in list(anteriores)[-3:]):
            break
    return pausa


# ---------------------------------------------------------------- modelos

_CLIENTE = "https://use-tudu.com.br/"
_PRESTADOR = "https://use-tudu.com.br/tudu-professional"

MODELOS_PADRAO = {
    "publicos": [
        {
            "id": "cliente",
            "nome": "Cliente",
            "cor": "#f80e6e",
            "modelos": [
                {
                    "nome": "Boas-vindas com tutorial",
                    "texto": "Olá, {nome}! Aqui é da Tudü 💜\n\n"
                             "Preparamos um vídeo rápido mostrando como pedir um serviço na nossa plataforma "
                             "e receber orçamentos de prestadores.\n\n"
                             f"Acesse: {_CLIENTE}",
                },
                {
                    "nome": "Precisando de um serviço?",
                    "texto": "Oi, {nome}! Precisando de algum serviço em casa? 🔧\n\n"
                             "Veja no vídeo como é simples: você descreve o que precisa, recebe os orçamentos "
                             "e conversa com o prestador pela Tudü.\n\n"
                             f"Faça seu pedido: {_CLIENTE}",
                },
                {
                    "nome": "Para imagem",
                    "texto": "Olá, {nome}! Aqui é da Tudü 💜\n\n"
                             "Veja na imagem como pedir um serviço na nossa plataforma e receber orçamentos.\n\n"
                             f"Acesse: {_CLIENTE}",
                },
                {
                    "nome": "Só texto",
                    "texto": "Olá, {nome}! Aqui é da Tudü 💜\n\n"
                             "Precisando de um serviço? Faça seu pedido e receba orçamentos de prestadores.\n\n"
                             f"Acesse: {_CLIENTE}",
                },
                {
                    "nome": "Curto",
                    "texto": "Oi, {nome}! Neste vídeo a gente mostra como usar a Tudü. "
                             f"Qualquer dúvida, é só chamar 😊",
                },
            ],
        },
        {
            "id": "prestador",
            "nome": "Prestador",
            "cor": "#8a2be2",
            "modelos": [
                {
                    "nome": "Ativação com tutorial",
                    "texto": "Olá, {nome}! Aqui é da Tudü 💜\n\n"
                             "Assista ao vídeo e veja como usar a plataforma para encontrar pedidos "
                             "e enviar suas propostas.\n\n"
                             f"Acesse: {_PRESTADOR}",
                },
                {
                    "nome": "Chamada para voltar",
                    "texto": "Oi, {nome}! Faz um tempo que a gente não se fala 👋\n\n"
                             "Gravamos um vídeo mostrando o passo a passo para você enviar propostas "
                             "e conquistar mais clientes pela Tudü.\n\n"
                             f"Entre aqui: {_PRESTADOR}",
                },
                {
                    "nome": "Para imagem",
                    "texto": "Olá, {nome}! Aqui é da Tudü 💜\n\n"
                             "Veja na imagem como usar a plataforma para enviar propostas e conquistar clientes.\n\n"
                             f"Acesse: {_PRESTADOR}",
                },
                {
                    "nome": "Só texto",
                    "texto": "Olá, {nome}! Aqui é da Tudü 💜\n\n"
                             "Entre na plataforma para ver os pedidos e enviar suas propostas.\n\n"
                             f"Acesse: {_PRESTADOR}",
                },
                {
                    "nome": "Curto",
                    "texto": "Oi, {nome}! Neste vídeo a gente mostra como usar a Tudü como prestador. "
                             f"Qualquer dúvida, é só chamar 😊",
                },
            ],
        },
    ]
}


def carregar_modelos() -> list:
    """Lê modelos.json (cria com o padrão na primeira vez). Novos cenários entram por lá."""
    arquivo = pasta_do_programa() / "modelos.json"
    if not arquivo.exists():
        arquivo.write_text(json.dumps(MODELOS_PADRAO, ensure_ascii=False, indent=2), encoding="utf-8")
    try:
        publicos = json.loads(arquivo.read_text(encoding="utf-8-sig"))["publicos"]
        for p in publicos:
            assert p["id"] and p["nome"] and p["cor"] and p["modelos"]
            for m in p["modelos"]:
                assert m["nome"] and m["texto"]
        assert publicos
    except Exception as erro:
        raise ValueError(f"O arquivo modelos.json está com erro. Corrija ou apague o arquivo.\n\n{erro!r}")
    return publicos


def primeiro_nome(nome: str) -> str:
    partes = str(nome or "").split()
    return partes[0].capitalize() if partes else ""


def montar_mensagem(texto: str, nome: str) -> str:
    primeiro = primeiro_nome(nome)
    if primeiro:
        return texto.replace("{nome}", primeiro).strip()
    # Sem nome: "Olá, {nome}!" vira "Olá!"
    return re.sub(r",?[ \t]*\{nome\}", "", texto).strip()


# ---------------------------------------------------------------- planilha

@dataclass
class Contato:
    nome: str
    numero: str  # só dígitos, com 55
    # Só na fila do dashboard: cada pessoa já vem com a própria mensagem.
    mensagem: str = ""
    publico: str = ""
    situacao: str = ""
    pedido: str = ""
    pessoa: str = ""
    rotulo: str = ""  # motivo por extenso, para mostrar na tela
    contexto: str = ""  # por que entrou na fila, com o trecho da conversa (só na tela)
    anexo: str = ""  # nome de um arquivo da pasta "midias" que acompanha a mensagem


def formatar_telefone(valor):
    """Devolve 55 + DDD + número, ou None se não parecer um telefone brasileiro."""
    if valor is None:
        return None
    if isinstance(valor, float):
        if not valor.is_integer():
            return None
        valor = int(valor)
    digitos = re.sub(r"\D", "", str(valor)).lstrip("0")
    if len(digitos) in (10, 11):
        return "55" + digitos
    if len(digitos) in (12, 13) and digitos.startswith("55"):
        return digitos
    return None


def _normalizar(texto) -> str:
    sem_acento = unicodedata.normalize("NFKD", str(texto or "")).encode("ascii", "ignore").decode()
    return " ".join(sem_acento.lower().split())


def _ler_linhas(caminho: Path) -> list:
    sufixo = caminho.suffix.lower()
    if sufixo == ".csv":
        bruto = caminho.read_bytes()
        try:
            texto = bruto.decode("utf-8-sig")
        except UnicodeDecodeError:
            texto = bruto.decode("latin-1")
        separador = ";" if texto.split("\n")[0].count(";") >= texto.split("\n")[0].count(",") else ","
        return list(csv.reader(io.StringIO(texto, newline=""), delimiter=separador))
    if sufixo == ".xls":
        import xlrd
        aba = xlrd.open_workbook(str(caminho)).sheet_by_index(0)
        return [aba.row_values(i) for i in range(aba.nrows)]
    import openpyxl
    livro = openpyxl.load_workbook(caminho, read_only=True, data_only=True)
    try:
        return [list(linha) for linha in livro.worksheets[0].iter_rows(values_only=True)]
    finally:
        livro.close()


def arquivo_de_midia(nome: str) -> Path:
    """Arquivo da pasta "midias", ao lado do programa. Só o nome vale: caminhos vindos de fora são ignorados."""
    return pasta_do_programa() / "midias" / Path(str(nome).replace("\\", "/")).name


def formatar_para_tela(numero: str) -> str:
    """5511999990000 vira (11) 99999-0000."""
    n = numero[2:] if numero.startswith("55") and len(numero) > 11 else numero
    return f"({n[:2]}) {n[2:-4]}-{n[-4:]}" if len(n) >= 10 else numero


def ler_contatos(caminho):
    """Devolve (contatos sem repetição, lista de avisos)."""
    linhas = _ler_linhas(Path(caminho))
    if not linhas:
        raise ValueError("A planilha está vazia.")
    cabecalho = [_normalizar(c) for c in linhas[0]]
    # Uma coluna chamada exatamente "nome" vence "nome da mãe", por exemplo.
    col_nome = next((i for i, c in enumerate(cabecalho) if c == "nome"),
                    next((i for i, c in enumerate(cabecalho) if c.startswith("nome")), None))
    cols_tel = [i for i, c in enumerate(cabecalho)
                if c == "numero" or c.startswith("fone")
                or any(p in c for p in ("telefone", "celular", "whatsapp"))]
    if not cols_tel:
        raise ValueError('Não achei a coluna de telefone. A primeira linha precisa ter "nome" e "telefone".')

    extras = {c: cabecalho.index(c) for c in ("mensagem", "publico", "situacao", "pedido", "pessoa", "anexo") if c in cabecalho}

    contatos, vistos, invalidos, repetidos = [], set(), [], 0
    for numero_linha, linha in enumerate(linhas[1:], start=2):
        nome = ""
        if col_nome is not None and col_nome < len(linha):
            nome = str(linha[col_nome] or "").strip()
        for i in cols_tel:
            valor = linha[i] if i < len(linha) else None
            if valor in (None, ""):
                continue
            numero = formatar_telefone(valor)
            if not numero:
                invalidos.append(numero_linha)
            elif numero in vistos:
                repetidos += 1
            else:
                vistos.add(numero)
                dados_fila = {c: str(linha[j] or "").strip() for c, j in extras.items() if j < len(linha)}
                contatos.append(Contato(nome, numero, **dados_fila))

    avisos = []
    if col_nome is None:
        avisos.append('Sem coluna "nome": as mensagens vão sem o nome.')
    if invalidos:
        exemplos = ", ".join(map(str, invalidos[:5]))
        avisos.append(f"{len(invalidos)} telefone(s) inválido(s) ignorado(s) (linhas {exemplos}).")
    if repetidos:
        avisos.append(f"{repetidos} número(s) repetido(s) ignorado(s).")
    return contatos, avisos


def salvar_planilha_modelo(caminho):
    import openpyxl
    livro = openpyxl.Workbook()
    aba = livro.active
    aba.title = "contatos"
    aba.append(["nome", "telefone"])
    aba.append(["Maria da Silva", "(31) 99999-0000"])
    aba.column_dimensions["A"].width = 32
    aba.column_dimensions["B"].width = 20
    for celula in aba["B"]:
        celula.number_format = "@"
    livro.save(caminho)


# ---------------------------------------------------------------- histórico

class Historico:
    """registros/envios.csv: serve de relatório e evita mandar o mesmo vídeo duas vezes."""

    CAMPOS = ["data", "publico", "nome", "numero", "video", "status", "detalhe"]
    # "não confirmado" também conta: na dúvida, não repete.
    JA_RECEBEU = ("enviado", "não confirmado")

    def __init__(self, arquivo: Path = None):
        self.arquivo = arquivo or pasta_do_programa() / "registros" / "envios.csv"

    def ja_enviados(self, publico: str, video: str) -> set:
        if not self.arquivo.exists():
            return set()
        with open(self.arquivo, encoding="utf-8-sig", newline="") as f:
            return {l["numero"] for l in csv.DictReader(f, delimiter=";")
                    if l["publico"] == publico and l["video"] == video and l["status"] in self.JA_RECEBEU}

    def chamados_desde(self, dias: int) -> set:
        """Números que já receberam alguma coisa nos últimos dias, de qualquer público."""
        if not self.arquivo.exists():
            return set()
        limite = datetime.now() - timedelta(days=dias)
        with open(self.arquivo, encoding="utf-8-sig", newline="") as f:
            return {l["numero"] for l in csv.DictReader(f, delimiter=";")
                    if l["status"] in self.JA_RECEBEU and datetime.strptime(l["data"], "%d/%m/%Y %H:%M:%S") > limite}

    def recebidos(self) -> list:
        """(número, envio, quando) de tudo que chegou a alguém: base das travas contra repetição."""
        if not self.arquivo.exists():
            return []
        with open(self.arquivo, encoding="utf-8-sig", newline="") as f:
            return [(l["numero"], l["video"], datetime.strptime(l["data"], "%d/%m/%Y %H:%M:%S"))
                    for l in csv.DictReader(f, delimiter=";") if l["status"] in self.JA_RECEBEU]

    def enviados_hoje(self) -> int:
        """Mensagens que saíram hoje deste número (fila e envio manual): base do teto diário."""
        if not self.arquivo.exists():
            return 0
        hoje = datetime.now().strftime("%d/%m/%Y")
        with open(self.arquivo, encoding="utf-8-sig", newline="") as f:
            return sum(1 for l in csv.DictReader(f, delimiter=";")
                       if l["data"].startswith(hoje) and l["status"] in self.JA_RECEBEU)

    def registrar(self, publico, contato: Contato, video, status, detalhe=""):
        self.arquivo.parent.mkdir(parents=True, exist_ok=True)
        novo = not self.arquivo.exists()
        with open(self.arquivo, "a", encoding="utf-8-sig" if novo else "utf-8", newline="") as f:
            escritor = csv.DictWriter(f, fieldnames=self.CAMPOS, delimiter=";")
            if novo:
                escritor.writeheader()
            escritor.writerow({
                "data": datetime.now().strftime("%d/%m/%Y %H:%M:%S"), "publico": publico,
                "nome": contato.nome, "numero": contato.numero, "video": video,
                "status": status, "detalhe": detalhe,
            })
