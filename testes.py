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

    def test_horario(self):
        self.assertTrue(fila.dentro_do_horario(datetime(2026, 12, 17, 9, 0)))
        self.assertFalse(fila.dentro_do_horario(datetime(2026, 12, 17, 20, 0)))
        self.assertFalse(fila.dentro_do_horario(datetime(2026, 12, 20, 10, 0)))  # domingo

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
