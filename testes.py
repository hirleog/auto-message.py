"""Testes que não enviam nada. Rodar: .venv\\Scripts\\python testes.py"""
import tempfile
import unittest
from datetime import datetime
from pathlib import Path

import dados
import fila


class Testes(unittest.TestCase):
    def test_telefones(self):
        self.assertEqual(dados.formatar_telefone("(31) 99999-0000"), "5531999990000")
        self.assertEqual(dados.formatar_telefone(31999990000.0), "5531999990000")
        self.assertEqual(dados.formatar_telefone("+55 31 3333-0000"), "553133330000")
        self.assertEqual(dados.formatar_telefone("55 99999-0000"), "5555999990000")  # DDD 55
        self.assertIsNone(dados.formatar_telefone("9999-0000"))
        self.assertIsNone(dados.formatar_telefone(None))

    def test_mensagem(self):
        self.assertEqual(dados.montar_mensagem("Olá, {nome}!", "maria souza"), "Olá, Maria!")
        self.assertEqual(dados.montar_mensagem("Olá, {nome}!", ""), "Olá!")

    def test_pausas(self):
        pausas = []
        for _ in range(2000):
            pausa = dados.proxima_pausa(pausas)
            self.assertTrue(10 <= pausa <= 30)
            self.assertTrue(all(abs(pausa - p) >= 2 for p in pausas[-3:]))
            pausas.append(pausa)

    def test_planilha_da_fila(self):
        with tempfile.TemporaryDirectory() as pasta:
            arquivo = Path(pasta) / "fila.csv"
            arquivo.write_bytes(('\ufeffnome;telefone;publico;situacao;pedido;pessoa;mensagem\r\n'
                                 '"Ana";"5531999990001";"cliente";"proposta_sem_resposta";"123";"7";"Oi, Ana!\n\nAcesse: x"\r\n').encode("utf-8"))
            contatos, avisos = dados.ler_contatos(arquivo)
            self.assertEqual(avisos, [])
            c = contatos[0]
            self.assertEqual((c.publico, c.situacao, c.pedido, c.pessoa), ("cliente", "proposta_sem_resposta", "123", "7"))
            self.assertEqual(c.mensagem, "Oi, Ana!\n\nAcesse: x")
            historico = dados.Historico(Path(pasta) / "envios.csv")
            historico.registrar("cliente", c, "fila x", "enviado")
            self.assertEqual(historico.chamados_desde(3), {c.numero})

    def test_midia_so_pelo_nome(self):
        esperado = dados.pasta_do_programa() / "midias" / "segredo.txt"
        self.assertEqual(dados.arquivo_de_midia("..\\..\\segredo.txt"), esperado)
        self.assertEqual(dados.arquivo_de_midia("C:/x/segredo.txt"), esperado)

    def test_filtro_de_motivos(self):
        lista = [dados.Contato("A", "1", situacao="documento_recusado"), dados.Contato("B", "2", situacao="tutorial_cliente")]
        self.assertEqual(fila.filtrar_por_motivo(lista, None), lista)
        self.assertEqual(fila.filtrar_por_motivo(lista, ["documento_recusado"]), lista[:1])

    def test_anexo_por_motivo(self):
        contato = dados.Contato("A", "1", situacao="tutorial_cliente", anexo="tutorial-cliente.mp4")
        self.assertEqual(fila.com_anexo(contato, {}), contato)
        self.assertEqual(fila.com_anexo(contato, {"tutorial_cliente": "anexo-x.pdf"}).anexo, "anexo-x.pdf")

    def test_historico_das_execucoes(self):
        from datetime import datetime
        with tempfile.TemporaryDirectory() as pasta:
            fila.pasta_do_programa = dados.pasta_do_programa = lambda: Path(pasta)
            (Path(pasta) / "robo.json").write_text('{"agendado_desde": "2026-12-16"}')
            i = fila.iniciar_execucao()
            fila.finalizar_execucao(i, "ok", 5)
            agora = datetime.now().replace(hour=22, minute=0)  # horário já passou
            hoje = fila.historico_das_execucoes(agora, "09:15")[0]
            self.assertEqual((hoje["resultado"], hoje["enviados"]), ("ok", 5))
            sem = fila.historico_das_execucoes(agora.replace(day=agora.day) , "09:15")
            self.assertTrue(all(l["resultado"] != "aguardando" for l in sem))
            vazio = fila.historico_das_execucoes(agora, "09:15", dias=1)
            self.assertEqual(len(vazio), 1)

    def test_historico_com_varios_horarios(self):
        import json
        from datetime import datetime
        with tempfile.TemporaryDirectory() as pasta:
            fila.pasta_do_programa = dados.pasta_do_programa = lambda: Path(pasta)
            (Path(pasta) / "robo.json").write_text('{"agendado_desde": "2000-01-01"}')
            agora = datetime(2026, 12, 16, 12, 0)  # quarta-feira, meio-dia
            (Path(pasta) / "registros").mkdir()
            (Path(pasta) / "registros" / "execucoes.json").write_text(json.dumps([
                {"id": "2026-12-16T08:00:01", "dia": "2026-12-16", "hora": "08:00", "resultado": "ok",
                 "enviados": 5, "conferir": 0, "falhas": 0, "detalhe": ""},
                {"id": "2026-12-16T10:00:01", "dia": "2026-12-16", "hora": "10:00", "resultado": "nada",
                 "enviados": 0, "conferir": 0, "falhas": 0, "detalhe": ""}]))
            hoje = fila.historico_das_execucoes(agora, ["08:00", "09:00", "10:00", "15:00"], dias=1)
            resultados = sorted((l["hora"], l["resultado"]) for l in hoje)
            # o 09:00 não tem execução (a das 08:00 é anterior): "não rodou"; o 15:00 ainda não chegou
            self.assertEqual(resultados, [("08:00", "ok"), ("09:00", "nao_rodou"), ("10:00", "nada"),
                                          ("15:00", "aguardando")])
            falhou = fila.historico_das_execucoes(agora, ["08:00", "11:00"], dias=1)
            self.assertIn(("11:00", "nao_rodou"), [(l["hora"], l["resultado"]) for l in falhou])

    def test_horario_fora_da_faixa_e_nome_das_tarefas(self):
        self.assertEqual(fila._validar_horario("9:30"), "09:30")
        for ruim in ("07:59", "20:00", "abc"):
            with self.assertRaises(RuntimeError):
                fila._validar_horario(ruim)
        self.assertEqual(fila._nome_da_tarefa(0, "09:00"), fila.TAREFA)
        self.assertEqual(fila._nome_da_tarefa(2, "10:30"), fila.TAREFA + "-1030")

    def test_trava_contra_repeticao(self):
        agora = datetime(2026, 12, 22, 15, 0)
        def pessoa(numero, motivo):
            return dados.Contato("", numero, "oi", "cliente", motivo)
        contatos = [pessoa("1", "cliente_sem_pedido"), pessoa("2", "cliente_sem_pedido"),
                    pessoa("3", "tutorial_cliente"), pessoa("4", "pedido_sem_proposta")]
        recebidos = [("1", "fila cliente_sem_pedido", datetime(2026, 12, 22, 9, 0)),
                     ("3", "fila cliente_sem_pedido", datetime(2026, 12, 22, 9, 0)),  # mesmo dia: nem tutorial
                     ("4", "video.mp4", datetime(2026, 12, 19, 9, 0)),  # já passaram os 3 dias
                     ("9", "fila remarketing", datetime(2026, 12, 12, 9, 0))]  # saiu da fila, ainda espera
        travados, resumo = fila.bloqueios(contatos, recebidos, agora)
        self.assertEqual(sorted(travados), [0, 2])
        self.assertEqual(resumo["cliente_sem_pedido"][:2], (1, 2))  # um liberado; 1 e 3 aguardando
        self.assertEqual(resumo["tutorial_cliente"], (0, 1, datetime(2026, 12, 23)))
        self.assertEqual(resumo["pedido_sem_proposta"], (1, 0, None))
        self.assertEqual(resumo["remarketing"], (0, 1, datetime(2027, 1, 11, 9, 0)))
        self.assertEqual(fila.prazo(datetime(2026, 12, 23), agora), "libera amanhã")
        self.assertEqual(fila.prazo(datetime(2026, 12, 29, 9, 0), agora), "libera em 7 dias")

    def test_link_sempre_do_site(self):
        api = "https://api-dash.use-tudu.com.br/r/"
        site = "https://use-tudu.com.br/r/"
        self.assertEqual(fila.link_do_site(f"Acesse: {api}c1a-cp"), f"Acesse: {site}c1a-cp")
        self.assertEqual(fila.link_do_site(f"{api}g39097723"), f"{site}g39097723")
        longo = f"{site}c1a-cp-82676210-19/eyJh.eyJi.c2ln_-x\n\nSAIR"
        self.assertEqual(fila.link_do_site(longo), longo)
        self.assertEqual(fila.link_do_site("https://link.use-tudu.com.br/r/c1a-cp"), "https://link.use-tudu.com.br/r/c1a-cp")
        self.assertEqual(fila.link_do_site("https://use-tudu.com.br/"), "https://use-tudu.com.br/")

    def test_niveis_agenda_e_teto(self):
        from datetime import datetime
        urgente = dados.Contato("A", "1", situacao="combinou_sem_pagar")
        normal = dados.Contato("B", "2", situacao="tutorial_cliente")
        baixa = dados.Contato("C", "3", situacao="remarketing")
        todos = [baixa, normal, urgente]
        self.assertEqual(fila.ordenar_por_prioridade(todos), [urgente, normal, baixa])
        self.assertEqual(fila.filtrar_por_nivel(todos, "urgente"), [urgente])
        self.assertEqual(fila.filtrar_por_nivel(todos, "todos"), todos)
        for motivo in fila.MOTIVOS:  # todo motivo tem nível
            self.assertIn(motivo, fila.NIVEL_DO_MOTIVO)
        agenda = fila._ler_agenda([{"hora": "13:00", "nivel": "urgente", "max": 8}, {"hora": "9:00", "nivel": "xx"},
                                   {"lixo": 1}, "texto"])
        self.assertEqual([(l["hora"], l["nivel"]) for l in agenda], [("09:00", "todos"), ("13:00", "urgente")])
        self.assertIsNone(fila.linha_da_agenda(datetime(2026, 12, 16, 8, 0), agenda))
        self.assertEqual(fila.linha_da_agenda(datetime(2026, 12, 16, 13, 0, 5), agenda)["nivel"], "urgente")
        self.assertEqual(fila.linha_da_agenda(datetime(2026, 12, 16, 12, 59), agenda)["hora"], "09:00")
        self.assertEqual(sum(l["max"] for l in fila.AGENDA_SUGERIDA), fila.TETO_DIARIO)
        with tempfile.TemporaryDirectory() as pasta:
            fila.pasta_do_programa = dados.pasta_do_programa = lambda: Path(pasta)
            fila.salvar_agenda(fila.AGENDA_SUGERIDA, 40)
            cfg = fila.configuracao()
            self.assertEqual((len(cfg["agenda"]), cfg["teto_diario"]), (8, 40))
            h = dados.Historico(Path(pasta) / "envios.csv")
            self.assertEqual(h.enviados_hoje(), 0)
            h.registrar("cliente", urgente, "fila x", "enviado")
            h.registrar("cliente", normal, "fila x", "não confirmado")
            h.registrar("cliente", baixa, "fila x", "erro")
            self.assertEqual(h.enviados_hoje(), 2)

    def test_comunidade_config_e_servidor(self):
        import json, threading
        from http.server import BaseHTTPRequestHandler, HTTPServer
        recebidos = []
        versao = [3]

        class Falso(BaseHTTPRequestHandler):
            def _responder(self, corpo):
                dados_ = json.dumps(corpo).encode()
                self.send_response(200); self.send_header("Content-Length", str(len(dados_))); self.end_headers()
                self.wfile.write(dados_)

            def do_GET(self):
                self._responder({"ligada": self.path.endswith("comunidade"), "versao": versao[0], "itens": [{"id_pedido": "1", "mensagem": "m"}, {"id_pedido": "", "mensagem": "x"}]})

            def do_POST(self):
                recebidos.append((self.path, json.loads(self.rfile.read(int(self.headers["Content-Length"]))), self.headers["x-robo-chave"]))
                self._responder({"ok": True})

            def log_message(self, *a):
                pass

        servidor = HTTPServer(("127.0.0.1", 0), Falso)
        threading.Thread(target=servidor.serve_forever, daemon=True).start()
        with tempfile.TemporaryDirectory() as pasta:
            fila.pasta_do_programa = dados.pasta_do_programa = lambda: Path(pasta)
            (Path(pasta) / "robo.json").write_text(json.dumps({"endereco": f"http://127.0.0.1:{servidor.server_port}", "chave": "k", "comunidade": {"nome": "Tudu"}}))
            cfg = fila.configuracao()
            self.assertEqual(cfg["comunidade"]["nome"], "Tudu")
            self.assertTrue(cfg["comunidade"]["link"].startswith("https://chat.whatsapp.com/"))  # completou o que faltava
            self.assertFalse(fila.comunidade_pronta(cfg))  # desligada por padrão
            fila.salvar_comunidade("Tudu Prestadores", "https://chat.whatsapp.com/x", True)
            self.assertTrue(fila.comunidade_pronta())
            self.assertEqual(fila.buscar_comunidade(fila.configuracao()), [{"id_pedido": "1", "mensagem": "m"}])
            versao[0] = 2  # servidor antigo, que ainda manda pedido velho: não posta
            self.assertIsNone(fila.buscar_comunidade(fila.configuracao()))
            fila.devolver_comunidade(fila.configuracao(), "1", "enviado")
            self.assertEqual(recebidos, [("/robo/fila-ativacao/comunidade/resultado", {"itens": [{"id_pedido": "1", "status": "enviado"}]}, "k")])
        servidor.shutdown()

    def test_horario(self):
        self.assertTrue(fila.dentro_do_horario(datetime(2026, 12, 17, 9, 0)))
        self.assertFalse(fila.dentro_do_horario(datetime(2026, 12, 17, 20, 0)))
        self.assertFalse(fila.dentro_do_horario(datetime(2026, 12, 20, 10, 0)))  # domingo
        self.assertTrue(fila.dentro_do_horario(datetime(2026, 12, 17, 21, 50), ate=fila.ATE_QUE_HORAS_COMUNIDADE))
        self.assertFalse(fila.dentro_do_horario(datetime(2026, 12, 17, 22, 0), ate=fila.ATE_QUE_HORAS_COMUNIDADE))

    def test_feriado_sem_disparo(self):
        for quando in (datetime(2026, 12, 25, 10), datetime(2027, 1, 1, 10), datetime(2027, 3, 26, 10), datetime(2027, 7, 9, 10)):
            self.assertFalse(fila.dentro_do_horario(quando), quando)
            self.assertFalse(fila.dentro_do_horario(quando, ate=fila.ATE_QUE_HORAS_COMUNIDADE), quando)
        self.assertTrue(fila.dentro_do_horario(datetime(2026, 12, 24, 10)))
        self.assertTrue(fila.dentro_do_horario(datetime(2026, 12, 26, 10)))

    def test_colunas_extras(self):
        with tempfile.TemporaryDirectory() as pasta:
            csv = Path(pasta) / "lista.csv"
            csv.write_text("Nome da mãe;E-mail;Número do CPF;Nome;Número de Telefone\n"
                           "Rita;a@a.com;12345678901;Ana;31999990001\n", encoding="utf-8")
            contatos, avisos = dados.ler_contatos(csv)
            self.assertEqual([(c.nome, c.numero) for c in contatos], [("Ana", "5531999990001")])
            self.assertEqual(avisos, [])

    def test_planilha_e_historico(self):
        with tempfile.TemporaryDirectory() as pasta:
            modelo = Path(pasta) / "modelo.xlsx"
            dados.salvar_planilha_modelo(modelo)
            contatos, avisos = dados.ler_contatos(modelo)
            self.assertEqual([(c.nome, c.numero) for c in contatos], [("Maria da Silva", "5531999990000")])
            self.assertEqual(avisos, [])

            csv = Path(pasta) / "lista.csv"
            csv.write_text("Nome;Telefone 1;Telefone 2\nAna;31999990001;31999990001\nBia;123;\n", encoding="utf-8")
            contatos, avisos = dados.ler_contatos(csv)
            self.assertEqual(len(contatos), 1)
            self.assertEqual(len(avisos), 2)

            historico = dados.Historico(Path(pasta) / "envios.csv")
            historico.registrar("cliente", contatos[0], "a.mp4", "enviado")
            historico.registrar("cliente", dados.Contato("X", "5500"), "a.mp4", "erro")
            self.assertEqual(historico.ja_enviados("cliente", "a.mp4"), {contatos[0].numero})
            self.assertEqual(historico.ja_enviados("prestador", "a.mp4"), set())


if __name__ == "__main__":
    unittest.main()
