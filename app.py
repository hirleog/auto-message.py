"""Disparador Tudü: envia mensagens, com vídeo ou imagem opcional, pelo WhatsApp Web."""
import hashlib
import os
import queue
import subprocess
import sys
import time
import threading
from datetime import datetime
from pathlib import Path
from tkinter import filedialog, messagebox, ttk

import customtkinter as ctk
from PIL import Image, ImageDraw

import dados
import fila as fila_do_dia
from whatsapp import Cancelado, NumeroInvalido, WhatsApp

FUNDO, CARTAO, TINTA, SUAVE, BORDA = "#f8fafc", "#ffffff", "#0f172a", "#64748b", "#e2e8f0"
SUCESSO, AVISO, PERIGO = "#2e7d32", "#b26a00", "#d32f2f"
MODO_MODELO, MODO_LIVRE = "Usar um modelo", "Escrever a minha"
LIMITE_VIDEO_MB = 64
IMAGENS = (".jpg", ".jpeg", ".png")
TIPOS_DE_ANEXO = [("Imagem, vídeo ou PDF", "*.mp4 *.jpg *.jpeg *.png *.pdf"), ("Todos os arquivos", "*.*")]
MOTIVOS_DE_CLIENTE = {"combinou_sem_pagar", "valor_sem_resposta", "pergunta_sem_resposta", "proposta_sem_resposta",
                      "tutorial_cliente",
                      "cliente_sem_pedido", "remarketing"}
ABA_FILA, ABA_MANUAL = "Fila do dia", "Envio manual"
COR_FILA = "#f80e6e"
RESULTADOS = {"enviado": "✔ Enviado", "não confirmado": "? Conferir", "número inválido": "✖ Número inválido",
              "erro": "✖ Falhou", "sem anexo": "✖ Falta o anexo"}


def escurecer(cor: str, fator=0.85) -> str:
    return "#" + "".join(f"{int(int(cor[i:i + 2], 16) * fator):02x}" for i in (1, 3, 5))


def faixa_gradiente(largura=2560, altura=60) -> Image.Image:
    """Cabeçalho com o gradiente e o logo da Tudü."""
    a, b = (0x7c, 0x3a, 0xed), (0xdb, 0x27, 0x77)
    linha = Image.new("RGB", (largura, 1))
    linha.putdata([tuple(int(a[c] + (b[c] - a[c]) * x / (largura - 1)) for c in range(3)) for x in range(largura)])
    faixa = linha.resize((largura, altura))
    try:
        logo = Image.open(dados.recurso("logo.png")).convert("RGBA")
        logo = logo.crop(logo.getbbox())
        logo = logo.resize((int(logo.width * 28 / logo.height), 28), Image.LANCZOS)
        branco = Image.new("RGBA", logo.size, (255, 255, 255, 255))
        faixa.paste(branco, (28, (altura - 28) // 2), logo.getchannel("A"))
    except OSError:
        ImageDraw.Draw(faixa).text((28, 22), "Tudü", fill="white")
    return faixa


class App(ctk.CTk):
    def __init__(self, automatico=False, so_comunidade=False):
        super().__init__(fg_color=FUNDO)
        self.automatico = automatico  # aberto pelo agendamento do Windows: envia sem perguntar e fecha
        ctk.set_appearance_mode("light")
        self.title("Disparador Tudü")
        self.geometry("1120x760")
        self.minsize(900, 560)
        self.after(200, lambda: self.state("zoomed"))

        self.publicos = dados.carregar_modelos()
        self.publico = self.publicos[0]
        self.contatos = []  # planilha do envio manual
        self.contatos_fila = []  # quem o dashboard mandou chamar
        self.fila_de_teste = False
        try:
            self.anexos = dict(fila_do_dia.configuracao().get("anexos") or {})
        except RuntimeError:
            self.anexos = {}  # o erro do robo.json aparece ao lado da chave
        self.execucao = None  # id da execução automática no histórico
        self.contagem = {"enviado": 0, "conferir": 0, "falhou": 0}
        self.lote_automatico = 0
        self.comunidade_feita = False  # no envio automático, a comunidade vem depois da fila
        self.ultimo_problema = ""
        self.desmarcados = set()  # posições da fila que o usuário desmarcou
        self.travados = {}  # posição da fila -> quando a pessoa volta a poder receber
        self.motivos_travados = {}  # motivo travado -> se estava marcado antes da trava
        self.fila_carregada = False
        self.resultados = {}  # posição da fila -> o que aconteceu no envio
        self.buscando = False
        self.aba = ABA_FILA
        self.video = None
        self.texto_livre = "Olá, {nome}! "
        self.historico = dados.Historico()
        self.fila = queue.Queue()
        self.parar = threading.Event()
        self.zap = WhatsApp(lambda t: self.fila.put(("log", t, SUAVE)), self.parar)
        self.ocupado = False
        self.tarefas = queue.Queue()
        # Um único fio conversa com o Chrome, para duas ações nunca se cruzarem.
        threading.Thread(target=self._trabalhador, daemon=True).start()

        self._montar()
        self._escolher_publico(self.publico["nome"])
        self._trocar_aba(ABA_FILA)
        self._avisar_vazio("A fila ainda não foi carregada.\nConfira a chave abaixo e clique em Atualizar fila.")
        self._mostrar_agendamento()
        self.protocol("WM_DELETE_WINDOW", self._sair)
        self.after(150, self._ler_fila)
        self._mostrar_chave()
        self._mostrar_ultimo()
        if not automatico and fila_do_dia.estado_da_chave() == "salva":
            self._avisar_dashboard()
        if so_comunidade:
            self.after(1500, self._rodar_comunidade)
        elif automatico:
            self.after(1500, self._rodar_automatico)
        elif fila_do_dia.estado_da_chave() == "salva":
            self.after(600, self._atualizar_fila)

    # ============================================================ tela

    def fonte(self, tamanho, peso="normal", titulo=False):
        return ctk.CTkFont(family="Segoe UI Semibold" if titulo else "Segoe UI", size=tamanho, weight=peso)

    def _cartao(self, pai, titulo):
        cartao = ctk.CTkFrame(pai, fg_color=CARTAO, corner_radius=18, border_width=1, border_color=BORDA)
        cartao.pack(fill="x", padx=(0, 6), pady=(0, 12))
        ctk.CTkLabel(cartao, text=titulo, font=self.fonte(16, titulo=True), text_color=TINTA,
                     anchor="w").pack(fill="x", padx=18, pady=(14, 6))
        return cartao

    def _botao(self, pai, texto, comando, principal=False, **extra):
        estilo = dict(corner_radius=14, height=38, font=self.fonte(13, titulo=True), command=comando, text=texto)
        if not principal:
            estilo.update(fg_color=CARTAO, hover_color="#f1f5f9", text_color=TINTA, border_width=1,
                          border_color=BORDA)
        estilo.update(extra)
        botao = ctk.CTkButton(pai, **estilo)
        self.travaveis.append(botao)
        return botao

    def _montar(self):
        self.travaveis = []
        faixa = faixa_gradiente()
        ctk.CTkLabel(self, text="", image=ctk.CTkImage(faixa, size=faixa.size), anchor="w",
                     height=60).place(x=0, y=0, relwidth=1)

        corpo = ctk.CTkFrame(self, fg_color="transparent")
        corpo.pack(fill="both", expand=True, padx=18, pady=(72, 12))
        corpo.grid_columnconfigure(0, weight=11, uniform="c")
        corpo.grid_columnconfigure(1, weight=9, uniform="c")
        corpo.grid_rowconfigure(0, weight=1)

        esquerda = ctk.CTkFrame(corpo, fg_color="transparent")
        esquerda.grid(row=0, column=0, sticky="nsew", padx=(0, 12))
        esquerda.grid_columnconfigure(0, weight=1)
        esquerda.grid_rowconfigure(1, weight=1)
        self.abas = ctk.CTkSegmentedButton(
            esquerda, values=[ABA_FILA, ABA_MANUAL], command=self._trocar_aba, height=42, corner_radius=14,
            font=self.fonte(14, titulo=True), fg_color="#e2e8f0", unselected_color="#e2e8f0",
            unselected_hover_color="#cbd5e1", selected_color=CARTAO, selected_hover_color=CARTAO, text_color=TINTA)
        self.abas.set(ABA_FILA)
        self.abas.grid(row=0, column=0, sticky="ew", pady=(0, 10))
        self.travaveis.append(self.abas)
        # A coluna rola: em janela baixa a lista de pessoas mantém altura própria e o envio automático fica logo abaixo.
        self.painel_fila = ctk.CTkScrollableFrame(esquerda, fg_color="transparent")
        self._montar_fila(self.painel_fila)
        passos = ctk.CTkScrollableFrame(esquerda, fg_color="transparent")
        self.painel_manual = passos
        lado = ctk.CTkFrame(corpo, fg_color="transparent")
        lado.grid(row=0, column=1, sticky="nsew")

        # 1. público
        c = self._cartao(passos, "1. Para quem vai")
        linha = ctk.CTkFrame(c, fg_color="transparent")
        linha.pack(fill="x", padx=18, pady=(0, 16))
        self.botoes_publico = {}
        for i, p in enumerate(self.publicos):
            linha.grid_columnconfigure(i % 3, weight=1, uniform="p")
            botao = ctk.CTkButton(linha, text=p["nome"], height=44, corner_radius=14,
                                  font=self.fonte(14, titulo=True),
                                  command=lambda n=p["nome"]: self._escolher_publico(n))
            botao.grid(row=i // 3, column=i % 3, sticky="ew", padx=3, pady=3)
            self.botoes_publico[p["nome"]] = botao
            self.travaveis.append(botao)

        # 2. lista
        c = self._cartao(passos, "2. Lista de contatos")
        linha = ctk.CTkFrame(c, fg_color="transparent")
        linha.pack(fill="x", padx=18)
        self._botao(linha, "Escolher planilha", self._escolher_planilha).pack(side="left")
        self._botao(linha, "Baixar planilha modelo", self._baixar_modelo).pack(side="left", padx=8)
        self.info_lista = ctk.CTkLabel(c, text="Colunas necessárias: nome e telefone.", font=self.fonte(12),
                                       text_color=SUAVE, anchor="w", justify="left", wraplength=480)
        self.info_lista.pack(fill="x", padx=18, pady=(8, 14))

        # 3. mensagem
        c = self._cartao(passos, "3. Mensagem")
        self.seletor_modo = ctk.CTkSegmentedButton(
            c, values=[MODO_MODELO, MODO_LIVRE], command=self._trocar_modo, corner_radius=12, height=34,
            fg_color="#f1f5f9", unselected_color="#f1f5f9", unselected_hover_color=BORDA, text_color=TINTA)
        self.seletor_modo.set(MODO_MODELO)
        self.seletor_modo.pack(fill="x", padx=18, pady=(0, 8))
        self.lista_modelos = ctk.CTkOptionMenu(
            c, values=["-"], command=lambda _: self._mostrar_texto(), height=36, corner_radius=12,
            fg_color="#f1f5f9", button_color=BORDA, button_hover_color="#cbd5e1", text_color=TINTA)
        self.lista_modelos.pack(fill="x", padx=18, pady=(0, 8))
        self.caixa = ctk.CTkTextbox(c, height=150, corner_radius=12, border_width=1, border_color=BORDA,
                                    fg_color=CARTAO, text_color=TINTA, wrap="word", font=self.fonte(13))
        self.caixa.pack(fill="x", padx=18)
        self.caixa.bind("<KeyRelease>", lambda _: self._digitou())
        self.caixa.bind("<<Paste>>", lambda _: self.after(50, self._digitou))
        self.dica_texto = ctk.CTkLabel(c, text="", font=self.fonte(12), text_color=SUAVE, anchor="w")
        self.dica_texto.pack(fill="x", padx=18, pady=(4, 12))
        self.travaveis += [self.seletor_modo, self.lista_modelos]

        # 4. vídeo
        c = self._cartao(passos, "4. Vídeo ou imagem (opcional)")
        linha = ctk.CTkFrame(c, fg_color="transparent")
        linha.pack(fill="x", padx=18, pady=(0, 14))
        self._botao(linha, "Anexar arquivo", self._escolher_video).pack(side="left")
        self.info_video = ctk.CTkLabel(linha, text="MP4, JPG, PNG ou PDF", font=self.fonte(12), text_color=SUAVE,
                                       anchor="w", justify="left", wraplength=320)
        self.info_video.pack(side="left", padx=10)
        self.botao_remover = self._botao(linha, "Remover anexo", self._remover_anexo, width=120,
                                         text_color=PERIGO)

        # teste
        c = self._cartao(passos, "Testar antes, com um número só")
        linha = ctk.CTkFrame(c, fg_color="transparent")
        linha.pack(fill="x", padx=18, pady=(0, 14))
        self.nome_teste = ctk.CTkEntry(linha, placeholder_text="Nome", width=130, height=38, corner_radius=12,
                                       border_color=BORDA)
        self.nome_teste.pack(side="left")
        self.numero_teste = ctk.CTkEntry(linha, placeholder_text="DDD + número", width=160, height=38,
                                         corner_radius=12, border_color=BORDA)
        self.numero_teste.pack(side="left", padx=8)
        self.botao_teste = self._botao(linha, "Enviar teste", self._enviar_teste)
        self.botao_teste.pack(side="left")

        # ---- lado direito: prévia, envio e andamento
        lado.grid_columnconfigure(0, weight=1)
        lado.grid_rowconfigure(0, weight=3)
        lado.grid_rowconfigure(4, weight=2)
        previa = ctk.CTkFrame(lado, fg_color="#efeae2", corner_radius=18)
        previa.grid(row=0, column=0, sticky="nsew")
        self.titulo_previa = ctk.CTkLabel(previa, text="", font=self.fonte(13, titulo=True), text_color=TINTA)
        self.titulo_previa.pack(anchor="w", padx=16, pady=(10, 4))
        self.contexto = ctk.CTkLabel(previa, text="", font=self.fonte(12), text_color=SUAVE, anchor="w",
                                     justify="left", wraplength=420)
        balao = ctk.CTkFrame(previa, fg_color="#d9fdd3", corner_radius=14)
        self.balao = balao
        balao.pack(anchor="e", padx=14, pady=(0, 14), fill="both", expand=True)
        self.previa_video = ctk.CTkLabel(balao, text="", fg_color="#111b21", text_color="white",
                                         corner_radius=10, width=280, height=44, font=self.fonte(12))
        self.previa_video.pack(padx=8, pady=(8, 4), fill="x")
        self.previa_texto = ctk.CTkTextbox(balao, width=300, height=90, fg_color="#d9fdd3", text_color=TINTA,
                                           wrap="word", font=self.fonte(13))
        self.previa_texto.pack(padx=6, pady=(0, 6), fill="both", expand=True)

        opcoes = ctk.CTkFrame(lado, fg_color="transparent")
        opcoes.grid(row=1, column=0, sticky="ew", pady=(8, 2))
        self.pular = ctk.CTkCheckBox(opcoes, text="Pular quem já recebeu este envio", font=self.fonte(12),
                                     text_color=TINTA, checkbox_width=20, checkbox_height=20)
        self.pular.select()
        self.pular.pack(side="left")
        self.limite = ctk.CTkEntry(opcoes, width=56, height=28, corner_radius=8, border_color=BORDA)
        self.limite.bind("<KeyRelease>", lambda _: self._pintar())
        self.limite.insert(0, "50")
        self.limite.pack(side="right")
        ctk.CTkLabel(opcoes, text="Máximo desta vez", font=self.fonte(12), text_color=TINTA).pack(
            side="right", padx=6)
        self.opcoes = opcoes

        acoes = ctk.CTkFrame(lado, fg_color="transparent")
        acoes.grid(row=2, column=0, sticky="ew", pady=2)
        self.botao_enviar = self._botao(acoes, "Enviar a fila", self._enviar, principal=True, height=46)
        self.botao_enviar.pack(side="left", fill="x", expand=True)
        self.botao_parar = ctk.CTkButton(acoes, text="Parar", width=90, height=46, corner_radius=14,
                                         fg_color=PERIGO, hover_color="#b71c1c", state="disabled",
                                         command=self._parar)
        self.botao_parar.pack(side="left", padx=(8, 0))

        quadro_barra = ctk.CTkFrame(lado, fg_color="transparent")
        quadro_barra.grid(row=3, column=0, sticky="ew", pady=(6, 6))
        self.info_pendentes = ctk.CTkLabel(quadro_barra, text="", font=self.fonte(12, titulo=True), text_color=TINTA,
                                           anchor="w", justify="left", wraplength=520)
        self.info_pendentes.pack(fill="x", pady=(0, 4))
        self.barra = ctk.CTkProgressBar(quadro_barra, height=8, fg_color=BORDA)
        self.barra.set(0)
        self.barra.pack(fill="x")
        self.log = ctk.CTkTextbox(lado, height=60, corner_radius=14, border_width=1, border_color=BORDA, fg_color=CARTAO,
                                  text_color=SUAVE, wrap="word", font=self.fonte(12))
        self.log.grid(row=4, column=0, sticky="nsew")
        for cor in (SUAVE, SUCESSO, AVISO, PERIGO):
            self.log.tag_config(cor, foreground=cor)
        self.log.configure(state="disabled")
        self._botao(lado, "Abrir relatórios", self._abrir_registros, height=28).grid(row=5, column=0, sticky="e", pady=(6, 0))

    def _montar_fila(self, pai):
        """A tela principal: quem chamar hoje e o envio automático."""
        pai.grid_columnconfigure(0, weight=1)
        pai.grid_rowconfigure(2, weight=1)

        topo = ctk.CTkFrame(pai, fg_color="transparent")
        topo.grid(row=0, column=0, sticky="ew", pady=(0, 8))
        self.botao_atualizar = self._botao(topo, "Atualizar fila", self._atualizar_fila, width=130)
        self.botao_atualizar.pack(side="right")
        self.info_fila = ctk.CTkLabel(topo, text="Quem chamar hoje, cada um com a mensagem pronta.",
                                      font=self.fonte(13), text_color=SUAVE, anchor="w", justify="left", wraplength=380)
        self.info_fila.pack(side="left", fill="x", expand=True)

        self._montar_filtros(pai)
        caixa = ctk.CTkFrame(pai, fg_color=CARTAO, corner_radius=18, border_width=1, border_color=BORDA)
        caixa.grid(row=2, column=0, sticky="nsew")
        caixa.grid_columnconfigure(0, weight=1)
        caixa.grid_rowconfigure(0, weight=1)
        escala = ctk.ScalingTracker.get_widget_scaling(self)
        estilo = ttk.Style(self)
        estilo.theme_use("clam")
        estilo.layout("Fila.Treeview", [("Fila.Treeview.treearea", {"sticky": "nswe"})])
        estilo.configure("Fila.Treeview", background=CARTAO, fieldbackground=CARTAO, foreground=TINTA,
                         borderwidth=0, rowheight=int(32 * escala), font=("Segoe UI", -int(13 * escala)))
        estilo.configure("Fila.Treeview.Heading", background=CARTAO, foreground=SUAVE, relief="flat",
                         font=("Segoe UI Semibold", -int(12 * escala)))
        estilo.map("Fila.Treeview", background=[("selected", "#fde7f1")], foreground=[("selected", TINTA)])
        self.tabela = ttk.Treeview(caixa, columns=("marca", "nome", "telefone", "pedido", "motivo", "envio"), show="headings",
                                   style="Fila.Treeview", selectmode="browse", height=10)
        for coluna, titulo, largura in (("marca", "", 36), ("nome", "Nome", 100), ("telefone", "Telefone", 120),
                                        ("pedido", "Pedido", 90), ("motivo", "Motivo", 180), ("envio", "Envio", 100)):
            self.tabela.heading(coluna, text=titulo, anchor="w")
            self.tabela.column(coluna, width=int(largura * escala), minwidth=int((36 if coluna == "marca" else 60) * escala),
                               stretch=coluna != "marca", anchor="w")
        self.tabela.grid(row=0, column=0, sticky="nsew", padx=(10, 0), pady=10)
        rolagem = ctk.CTkScrollbar(caixa, command=self.tabela.yview)
        rolagem.grid(row=0, column=1, sticky="ns", padx=(0, 4), pady=10)
        self.tabela.configure(yscrollcommand=rolagem.set)
        self.tabela.bind("<<TreeviewSelect>>", lambda _: self._atualizar_previa())
        self.tabela.bind("<Button-1>", self._clicou_na_tabela)
        self.tabela.bind("<space>", lambda _: [self._alternar(i) for i in self.tabela.selection()])
        self.vazio = ctk.CTkLabel(caixa, text="", font=self.fonte(13), text_color=SUAVE, fg_color=CARTAO,
                                  justify="center", wraplength=360)

        cartao = ctk.CTkFrame(pai, fg_color=CARTAO, corner_radius=18, border_width=1, border_color=BORDA)
        cartao.grid(row=3, column=0, sticky="ew", pady=(10, 0))
        linha = ctk.CTkFrame(cartao, fg_color="transparent")
        linha.pack(fill="x", padx=18, pady=(14, 4))
        ctk.CTkLabel(linha, text="Envio automático, todo dia", font=self.fonte(14, titulo=True),
                     text_color=TINTA).pack(side="left")
        self._botao(linha, "Agendar", self._agendar, width=90, height=34).pack(side="left", padx=(12, 0))
        self.botao_cancelar = self._botao(linha, "Cancelar", self._cancelar_agendamento, width=90, height=34,
                                          text_color=PERIGO)
        self._botao(linha, "+ Horário", self._adicionar_horario, width=90, height=34).pack(side="left", padx=(8, 0))
        self._botao(linha, "Usar sugestão", self._usar_sugestao, width=120, height=34).pack(side="left", padx=(8, 0))
        self.quadro_horarios = ctk.CTkFrame(cartao, fg_color="transparent")
        self.quadro_horarios.pack(fill="x", padx=18, pady=(2, 0))
        self.linhas = []  # um dicionário por horário: quadro, hora, nivel, maximo
        linha = ctk.CTkFrame(cartao, fg_color="transparent")
        linha.pack(fill="x", padx=18, pady=(2, 4))
        ctk.CTkLabel(linha, text="Máximo de mensagens por dia neste número:", font=self.fonte(12),
                     text_color=TINTA).pack(side="left")
        self.teto = ctk.CTkEntry(linha, width=56, height=30, corner_radius=10, border_color=BORDA)
        self.teto.insert(0, str(fila_do_dia.TETO_DIARIO))
        self.teto.pack(side="left", padx=8)
        self.info_agenda = ctk.CTkLabel(cartao, text="", font=self.fonte(12), anchor="w", justify="left",
                                        wraplength=480)
        self.info_agenda.pack(fill="x", padx=18)
        self.info_ultimo = ctk.CTkLabel(cartao, text="", font=self.fonte(12, titulo=True), anchor="w", justify="left",
                                        wraplength=480)
        self.info_ultimo.pack(fill="x", padx=18, pady=(4, 0))
        linha = ctk.CTkFrame(cartao, fg_color="transparent")
        linha.pack(fill="x", padx=18, pady=(8, 14))
        self.info_chave = ctk.CTkLabel(linha, text="", font=self.fonte(12, titulo=True))
        self.info_chave.pack(side="left")
        self.botao_acesso = self._botao(linha, "Configurar acesso", self._configurar_acesso, height=30)
        self.botao_acesso.pack(side="right")
        self._botao(linha, "Histórico dos disparos", self._abrir_historico, height=30, width=170).pack(
            side="right", padx=(0, 8))
        self._botao(linha, "Comunidade", self._abrir_comunidade, height=30, width=110).pack(side="right", padx=(0, 8))

    def _montar_filtros(self, pai):
        """Quais motivos entram no envio. Valem para o botão e, ao agendar, para o envio automático."""
        cartao = ctk.CTkFrame(pai, fg_color=CARTAO, corner_radius=18, border_width=1, border_color=BORDA)
        cartao.grid(row=1, column=0, sticky="ew", pady=(0, 10))
        atalhos = ctk.CTkFrame(cartao, fg_color="transparent")
        atalhos.pack(fill="x", padx=14, pady=(10, 4))
        # Um botão só: com todos marcados desmarca todos; senão marca todos.
        self.botao_todos = self._botao(atalhos, "Desmarcar todos", self._alternar_todos, width=130, height=28)
        self.botao_todos.pack(side="left", padx=(0, 6))
        for texto, filtro in (("Só clientes", lambda s: s in MOTIVOS_DE_CLIENTE),
                              ("Só prestadores", lambda s: s not in MOTIVOS_DE_CLIENTE)):
            self._botao(atalhos, texto, lambda f=filtro: self._marcar_motivos(f), width=60, height=28).pack(
                side="left", padx=(0, 6))
        grade = ctk.CTkFrame(cartao, fg_color="transparent")
        grade.pack(fill="x", padx=14, pady=(2, 10))
        self.filtros = {}
        for i, (situacao, nome) in enumerate(fila_do_dia.MOTIVOS.items()):
            grade.grid_columnconfigure(i % 3, weight=1, uniform="m")
            caixa = ctk.CTkCheckBox(grade, text=f"{nome} (0)", font=self.fonte(12), text_color=TINTA,
                                    checkbox_width=18, checkbox_height=18, fg_color=COR_FILA,
                                    hover_color=escurecer(COR_FILA), command=self._preencher_tabela)
            caixa.select()
            caixa.grid(row=i // 3, column=i % 3, sticky="w", pady=2)
            self.filtros[situacao] = caixa
            self.travaveis.append(caixa)

        linha = ctk.CTkFrame(cartao, fg_color="transparent")
        linha.pack(fill="x", padx=14, pady=(0, 10))
        for texto, acao, largura in (("📎 Anexar aos motivos marcados", self._anexar_aos_marcados, 210),
                                     ("Tirar anexo", self._tirar_anexo, 100)):
            botao = self._botao(linha, texto, acao, width=largura, height=28)
            botao.pack(side="left", padx=(0, 6))
            self.travaveis.append(botao)
        self.info_anexos = ctk.CTkLabel(linha, text="Opcional: imagem, vídeo ou PDF.", font=self.fonte(12),
                                        text_color=SUAVE, anchor="w", justify="left", wraplength=230)
        self.info_anexos.pack(side="left", padx=4)

    def _todos_marcados(self) -> bool:
        return all(caixa.get() for s, caixa in self.filtros.items() if s not in self.motivos_travados)

    def _alternar_todos(self):
        todos = self._todos_marcados()
        self._marcar_motivos(lambda s: not todos)

    def _marcar_motivos(self, filtro):
        for situacao, caixa in self.filtros.items():
            if situacao in self.motivos_travados:  # travado não se marca; só guarda a escolha para depois
                self.motivos_travados[situacao] = bool(filtro(situacao))
                continue
            caixa.select() if filtro(situacao) else caixa.deselect()
        self.desmarcados.clear()
        self._preencher_tabela()

    def _anexar_aos_marcados(self):
        motivos = [s for s, caixa in self.filtros.items() if caixa.get()]
        if not motivos:
            messagebox.showwarning("Nenhum motivo", "Marque os motivos que vão receber o anexo.")
            return
        caminho = filedialog.askopenfilename(title="Anexo para os motivos marcados", filetypes=TIPOS_DE_ANEXO)
        if not caminho:
            return
        nomes = ", ".join(fila_do_dia.MOTIVOS[s] for s in motivos)
        aviso = ("\n\nNos motivos de vídeo tutorial, ele substitui o tutorial."
                 if any(s.startswith("tutorial_") for s in motivos) else "")
        if not messagebox.askyesno("Confirmar anexo", f"Enviar \"{Path(caminho).name}\" para: {nomes}?{aviso}"):
            return
        self._gravar_anexo(motivos, caminho)

    def _tirar_anexo(self):
        self._gravar_anexo([s for s, caixa in self.filtros.items() if caixa.get()], None)

    def _gravar_anexo(self, motivos, caminho):
        try:
            fila_do_dia.salvar_anexo(motivos, caminho)
            self.anexos = dict(fila_do_dia.configuracao().get("anexos") or {})
        except (RuntimeError, OSError) as erro:
            messagebox.showerror("Anexo", str(erro))
            return
        self._mostrar_anexos()
        self._atualizar_previa()

    def _aplicar_travas(self):
        """Motivo sem ninguém liberado fica desmarcado e desabilitado, com o prazo para voltar."""
        if not self.fila_carregada:  # sem a fila não dá para saber quem está liberado
            return
        agora = datetime.now()
        # No modo de teste (homologação) não há intervalo entre avisos.
        recebidos = [] if self.fila_de_teste else self.historico.recebidos()
        self.travados, resumo = fila_do_dia.bloqueios(self.contatos_fila, recebidos, agora)
        for situacao, caixa in self.filtros.items():
            liberados, aguardando, proxima = resumo[situacao]
            travar = aguardando > 0 and liberados == 0
            nome = fila_do_dia.MOTIVOS[situacao]
            clipe = " 📎" if situacao in self.anexos else ""
            if travar:
                if situacao not in self.motivos_travados:
                    self.motivos_travados[situacao] = bool(caixa.get())
                caixa.deselect()
                texto = f"{nome}{clipe}\n🔒 {fila_do_dia.prazo(proxima, agora)}"
            else:
                if self.motivos_travados.pop(situacao, False):
                    caixa.select()
                espera = f" · {aguardando} 🔒" if aguardando else ""
                texto = f"{nome} ({liberados}{espera}){clipe}"
            caixa.configure(text=texto, state="disabled" if travar or self.ocupado else "normal")

    def _mostrar_anexos(self):
        self._aplicar_travas()
        nomes = sorted({n.removeprefix("anexo-") for n in self.anexos.values()})
        self.info_anexos.configure(text=f"📎 {', '.join(nomes)}" if nomes else "Opcional: imagem, vídeo ou PDF.",
                                   text_color=SUCESSO if nomes else SUAVE)

    def _motivos_marcados(self):
        """None quando todos estão marcados. Motivo travado conta pela escolha feita antes da trava."""
        marcados = [s for s, caixa in self.filtros.items() if self.motivos_travados.get(s, caixa.get())]
        return None if len(marcados) == len(self.filtros) else marcados

    def _visiveis(self) -> list:
        return [i for i, c in enumerate(self.contatos_fila)
                if c.situacao not in self.filtros
                or self.motivos_travados.get(c.situacao, self.filtros[c.situacao].get())]

    def _marcados(self) -> list:
        return [fila_do_dia.com_anexo(self.contatos_fila[i], self.anexos)
                for i in self._visiveis() if i not in self.desmarcados and i not in self.travados]

    def _preencher_tabela(self):
        self.tabela.delete(*self.tabela.get_children())
        agora = datetime.now()
        visiveis = self._visiveis()
        for i in visiveis:
            c = self.contatos_fila[i]
            self.tabela.insert("", "end", iid=str(i), values=(
                "🔒" if i in self.travados else "☐" if i in self.desmarcados else "☑",
                c.nome or "Sem nome", dados.formatar_para_tela(c.numero),
                f"#{c.pedido}" if c.pedido else "", c.rotulo or c.situacao,
                self.resultados.get(i) or (fila_do_dia.prazo(self.travados[i], agora) if i in self.travados else "")))
        if visiveis:
            self.vazio.place_forget()
            self.tabela.selection_set(str(visiveis[0]))
        else:
            self._avisar_vazio("Ninguém com os motivos marcados." if self.contatos_fila else "Ninguém para chamar agora.")
        self.botao_enviar.configure(text=self._texto_do_botao())
        self.botao_todos.configure(
            text="Desmarcar todos" if self._todos_marcados() else "Marcar todos")
        self._atualizar_previa()

    def _clicou_na_tabela(self, evento):
        linha = self.tabela.identify_row(evento.y)
        if linha and self.tabela.identify_column(evento.x) == "#1":
            self._alternar(linha)

    def _alternar(self, linha):
        if self.ocupado or int(linha) in self.travados:
            return
        self.desmarcados ^= {int(linha)}
        self.tabela.set(linha, "marca", "☐" if int(linha) in self.desmarcados else "☑")
        self.botao_enviar.configure(text=self._texto_do_botao())

    # ============================================================ estado

    def _trocar_aba(self, aba):
        self.aba = aba
        self.abas.set(aba)
        na_fila = aba == ABA_FILA
        (self.painel_manual if na_fila else self.painel_fila).grid_forget()
        (self.painel_fila if na_fila else self.painel_manual).grid(row=1, column=0, sticky="nsew")
        if na_fila:
            self.pular.pack_forget()
        else:
            self.pular.pack(side="left")
        self._pintar()
        self._atualizar_previa()

    def _pintar(self):
        """A fila usa o rosa da Tudü; no envio manual a cor acompanha o público escolhido."""
        cor = COR_FILA if self.aba == ABA_FILA else self.publico["cor"]
        self.botao_enviar.configure(fg_color=cor, hover_color=escurecer(cor), text=self._texto_do_botao())
        self.barra.configure(progress_color=cor)

    def _texto_do_botao(self) -> str:
        if self.ocupado:
            return "Enviando..."
        if self.aba == ABA_MANUAL:
            return "Enviar para a lista"
        total = len(self._marcados())
        self._mostrar_pendentes(total)
        return f"Enviar selecionados ({total})" if total else "Nada selecionado"

    def _mostrar_pendentes(self, total: int):
        """Antes do envio: quantas mensagens estão marcadas e quantas saem desta vez (o máximo vale por envio)."""
        if self.ocupado:
            return
        if self.aba != ABA_FILA or not total:
            self.info_pendentes.configure(text="")
            return
        try:
            maximo = int(self.limite.get())
        except (ValueError, AttributeError):
            maximo = 0
        saem = min(total, maximo) if maximo > 0 else total
        resto = total - saem
        texto = f"Pendentes de envio: {total}  ·  saem agora: {saem}"
        self.info_pendentes.configure(text=texto + (f"  ·  ficam para depois: {resto}" if resto else ""))

    def _selecionado(self):
        marcado = self.tabela.selection()
        return self.contatos_fila[int(marcado[0])] if marcado else None

    def _escolher_publico(self, nome):
        self.publico = next(p for p in self.publicos if p["nome"] == nome)
        cor = self.publico["cor"]
        escura = escurecer(cor)
        # A cor da janela muda com o público, para não mandar mensagem de um para o outro.
        for rotulo, botao in self.botoes_publico.items():
            if rotulo == nome:
                botao.configure(fg_color=cor, hover_color=escura, text_color="white")
            else:
                botao.configure(fg_color="#f1f5f9", hover_color=BORDA, text_color=TINTA)
        self.seletor_modo.configure(selected_color="#cbd5e1", selected_hover_color="#cbd5e1")
        self.pular.configure(fg_color=cor, hover_color=escura)
        self.lista_modelos.configure(values=[m["nome"] for m in self.publico["modelos"]])
        self.lista_modelos.set(self.publico["modelos"][0]["nome"])
        self._pintar()
        self._mostrar_texto()

    def _modelo_atual(self):
        nome = self.lista_modelos.get()
        return next(m for m in self.publico["modelos"] if m["nome"] == nome)

    def _texto(self) -> str:
        if self.seletor_modo.get() == MODO_LIVRE:
            return self.texto_livre.strip()
        return self._modelo_atual()["texto"]

    def _trocar_modo(self, _):
        self._mostrar_texto()

    def _mostrar_texto(self):
        livre = self.seletor_modo.get() == MODO_LIVRE
        self.caixa.configure(state="normal")
        self.caixa.delete("1.0", "end")
        self.caixa.insert("1.0", self.texto_livre if livre else self._modelo_atual()["texto"])
        self.caixa.configure(state="normal" if livre else "disabled", fg_color=CARTAO if livre else "#f8fafc")
        self.dica_texto.configure(text="Digite ou cole. {nome} vira o primeiro nome do contato." if livre
                                  else "{nome} vira o primeiro nome do contato.")
        self._atualizar_previa()

    def _digitou(self):
        if self.seletor_modo.get() == MODO_LIVRE:
            self.texto_livre = self.caixa.get("1.0", "end-1c")
            self._atualizar_previa()

    def _modo_fila(self) -> bool:
        return bool(self.contatos) and all(c.mensagem for c in self.contatos)

    def _atualizar_previa(self):
        anexo = self.video
        if self.aba == ABA_FILA:
            contato = self._selecionado()
            anexo = fila_do_dia.com_anexo(contato, self.anexos).anexo if contato else None
            titulo = f"Mensagem para {contato.nome or contato.numero}" if contato else "Mensagem da fila"
            texto = contato.mensagem if contato else "Atualize a fila para ver as mensagens."
        elif self._modo_fila():
            titulo, texto = "Primeira mensagem da planilha", self.contatos[0].mensagem
        else:
            titulo = f"Como o {self.publico['nome'].lower()} vai receber"
            texto = dados.montar_mensagem(self._texto(), self.contatos[0].nome if self.contatos else "Maria")
        self.titulo_previa.configure(text=titulo)
        porque = contato.contexto if self.aba == ABA_FILA and contato else ""
        self.contexto.pack_forget()
        if porque:
            self.contexto.configure(text=porque)
            self.contexto.pack(anchor="w", fill="x", padx=16, pady=(0, 8), before=self.balao)
        self.previa_texto.configure(state="normal")
        self.previa_texto.delete("1.0", "end")
        self.previa_texto.insert("1.0", texto)
        self.previa_texto.configure(state="disabled")
        if anexo and self.aba == ABA_FILA and not dados.arquivo_de_midia(anexo).is_file():
            rotulo = f"Falta o arquivo midias\\{Path(anexo).name}"
        elif not anexo:
            rotulo = "Sem anexo: vai só o texto"
        elif Path(anexo).suffix.lower() in IMAGENS:
            rotulo = f"Imagem: {Path(anexo).name}"
        elif Path(anexo).suffix.lower() == ".pdf":
            rotulo = f"📄  {Path(anexo).name}"
        else:
            rotulo = f"▶  {Path(anexo).name}"
        self.previa_video.configure(text=rotulo)

    def _escolher_planilha(self):
        caminho = filedialog.askopenfilename(title="Planilha de contatos",
                                             filetypes=[("Planilhas", "*.xlsx *.xls *.csv")])
        if not caminho:
            return
        try:
            self.contatos, avisos = dados.ler_contatos(caminho)
        except Exception as erro:
            self.contatos = []
            self.info_lista.configure(text=f"Não consegui ler a planilha: {erro}", text_color=PERIGO)
            return
        texto = f"{Path(caminho).name}: {len(self.contatos)} contato(s) prontos."
        if self._modo_fila():
            texto += "\nPlanilha da fila: cada pessoa recebe a própria mensagem (os passos 1 e 3 não valem para a lista)."
        if avisos:
            texto += "\n" + "\n".join(avisos)
        self.info_lista.configure(text=texto, text_color=AVISO if avisos else SUCESSO)
        self._atualizar_previa()

    def _baixar_modelo(self):
        caminho = filedialog.asksaveasfilename(title="Salvar planilha modelo", defaultextension=".xlsx",
                                               initialfile="contatos.xlsx", filetypes=[("Excel", "*.xlsx")])
        if caminho:
            try:
                dados.salvar_planilha_modelo(caminho)
                self._escrever(f"Planilha modelo salva em {caminho}", SUCESSO)
            except OSError as erro:
                messagebox.showerror("Não salvou", f"Feche a planilha se ela estiver aberta.\n\n{erro}")

    def _escolher_video(self):
        caminho = filedialog.askopenfilename(
            title="Vídeo ou imagem de ativação",
            filetypes=TIPOS_DE_ANEXO)
        if not caminho:
            return
        tamanho = os.path.getsize(caminho) / 1_048_576
        self.video = caminho
        texto = f"{Path(caminho).name} ({tamanho:.1f} MB)"
        if tamanho > LIMITE_VIDEO_MB:
            texto += "\nArquivo grande: o WhatsApp pode recusar. Se der erro, comprima o arquivo."
        self.info_video.configure(text=texto, text_color=AVISO if tamanho > LIMITE_VIDEO_MB else SUCESSO)
        self.botao_remover.pack(side="right")
        self._atualizar_previa()

    def _remover_anexo(self):
        self.video = None
        self.info_video.configure(text="MP4, JPG, PNG ou PDF", text_color=SUAVE)
        self.botao_remover.pack_forget()
        self._atualizar_previa()

    def _chave_envio(self, texto, video) -> str:
        """O que identifica um envio no relatório: o arquivo ou, sem anexo, a própria mensagem."""
        if video:
            return Path(video).name
        return "texto " + hashlib.sha1(texto.encode("utf-8")).hexdigest()[:10]

    def _abrir_registros(self):
        pasta = dados.pasta_do_programa() / "registros"
        pasta.mkdir(exist_ok=True)
        os.startfile(pasta)

    # ============================================================ fila do dia

    def _atualizar_fila(self):
        """Busca em segundo plano, para a janela não travar enquanto o servidor responde."""
        if self.buscando or self.ocupado:
            return
        self.buscando = True
        self.botao_atualizar.configure(state="disabled", text="Buscando...")

        def buscar():
            try:
                self.fila.put(("fila_ok", *fila_do_dia.buscar(fila_do_dia.configuracao())))
            except Exception as erro:
                self.fila.put(("fila_erro", str(erro)))

        threading.Thread(target=buscar, daemon=True).start()

    def _fim_da_busca(self):
        self.buscando = False
        self.botao_atualizar.configure(state="disabled" if self.ocupado else "normal", text="Atualizar fila")

    def _aplicar_fila(self, contatos, teste):
        self.contatos_fila, self.fila_de_teste = contatos, teste
        self.fila_carregada = True
        self.desmarcados, self.resultados = set(), {}
        self._mostrar_anexos()
        clientes = sum(1 for c in contatos if c.publico == "cliente")
        resumo = f"{len(contatos)} pessoa(s): {clientes} cliente(s) e {len(contatos) - clientes} prestador(es)."
        if teste:
            resumo += " Modo de teste."
        self.info_fila.configure(text=resumo, text_color=AVISO if teste else TINTA)
        self._preencher_tabela()
        self._escrever(f"Fila do dia: {resumo}", SUCESSO)

    def _avisar_vazio(self, texto):
        self.vazio.configure(text=texto)
        self.vazio.place(relx=0.5, rely=0.5, anchor="center")

    def _marcar_resultado(self, numero, situacao, status):
        for i, c in enumerate(self.contatos_fila):
            if c.numero == numero and c.situacao == situacao:
                self.resultados[i] = RESULTADOS.get(status, status)
                if self.tabela.exists(str(i)):
                    self.tabela.set(str(i), "envio", self.resultados[i])
                    self.tabela.see(str(i))

    def _adicionar_horario(self, hora: str = "", nivel: str = "todos", maximo=""):
        """Mais um horário do dia, com o nível de prioridade e o máximo daquele lote. Só vale depois de Agendar."""
        if len(self.linhas) >= 12:
            return
        quadro = ctk.CTkFrame(self.quadro_horarios, fg_color="transparent")
        quadro.pack(fill="x", pady=(0, 4))
        campo = ctk.CTkEntry(quadro, width=62, height=30, corner_radius=10, border_color=BORDA)
        campo.insert(0, hora)
        campo.pack(side="left")
        escolha = ctk.StringVar(value=fila_do_dia.NIVEIS.get(nivel, fila_do_dia.NIVEIS["todos"]))
        ctk.CTkOptionMenu(quadro, values=list(fila_do_dia.NIVEIS.values()), variable=escolha, width=160, height=30,
                          corner_radius=10, fg_color=BORDA, button_color=BORDA, button_hover_color="#cbd5e1",
                          text_color=TINTA, dropdown_text_color=TINTA).pack(side="left", padx=6)
        ctk.CTkLabel(quadro, text="até", font=self.fonte(12), text_color=SUAVE).pack(side="left")
        maxi = ctk.CTkEntry(quadro, width=48, height=30, corner_radius=10, border_color=BORDA,
                            placeholder_text="máx.")
        if maximo:
            maxi.insert(0, str(maximo))
        maxi.pack(side="left", padx=6)
        ctk.CTkLabel(quadro, text="mensagens", font=self.fonte(12), text_color=SUAVE).pack(side="left")
        item = {"quadro": quadro, "hora": campo, "nivel": escolha, "maximo": maxi}
        ctk.CTkButton(quadro, text="✕", width=26, height=30, fg_color="transparent", hover_color=BORDA,
                      text_color=PERIGO, command=lambda: self._tirar_horario(item)).pack(side="left", padx=(6, 0))
        self.linhas.append(item)
        if not hora:
            campo.focus_set()

    def _tirar_horario(self, item):
        item["quadro"].destroy()
        self.linhas.remove(item)

    def _limpar_horarios(self):
        for item in self.linhas:
            item["quadro"].destroy()
        self.linhas = []

    def _agenda_digitada(self) -> list:
        """Linhas preenchidas: [{hora, nivel, max}]. Máximo vazio vale o "Máximo desta vez"."""
        por_nome = {nome: chave for chave, nome in fila_do_dia.NIVEIS.items()}
        agenda = []
        for item in self.linhas:
            hora = item["hora"].get().strip()
            if not hora:
                continue
            texto = item["maximo"].get().strip()
            if texto and (not texto.isdigit() or int(texto) < 1):
                raise RuntimeError(f"O máximo do horário {hora} precisa ser um número maior que zero (ou fique vazio).")
            agenda.append({"hora": hora, "nivel": por_nome.get(item["nivel"].get(), "todos"),
                           "max": int(texto) if texto else 0})
        return agenda

    def _usar_sugestao(self):
        """Preenche uma agenda em lotes pequenos ao longo do dia. Só vale depois de clicar em Agendar."""
        self._limpar_horarios()
        for l in fila_do_dia.AGENDA_SUGERIDA:
            self._adicionar_horario(l["hora"], l["nivel"], l["max"])
        self.teto.delete(0, "end")
        self.teto.insert(0, str(fila_do_dia.TETO_DIARIO))
        self.info_agenda.configure(
            text="Sugestão carregada: 8 lotes pequenos ao longo do dia, sempre na ordem de prioridade, até zerar a fila ou "
                 "chegar ao máximo do dia. Ajuste se quiser e clique em Agendar para valer.",
            text_color=AVISO)

    def _mostrar_agendamento(self):
        horas = fila_do_dia.horarios_agendados()
        try:
            cfg = fila_do_dia.configuracao()
            agenda = {l["hora"]: l for l in cfg["agenda"]}
            motivos = cfg["motivos"]
            self.teto.delete(0, "end")
            self.teto.insert(0, str(cfg["teto_diario"]))
        except RuntimeError:
            agenda, motivos = {}, None
        if horas:
            self._limpar_horarios()
            for h in horas:
                l = agenda.get(h, {})
                self._adicionar_horario(h, l.get("nivel", "todos"), l.get("max") or "")
            quais = "todos os motivos" if motivos is None else ", ".join(
                fila_do_dia.MOTIVOS.get(m, m) for m in motivos)
            partes = []
            for h in horas:
                l = agenda.get(h)
                partes.append(f"{h} ({fila_do_dia.NIVEIS[l['nivel']].lower()}" + (f", até {l['max']}" if l["max"] else "")
                              + ")" if l else h)
            self.info_agenda.configure(text=f"✔ Agendado: {'; '.join(partes)}. Motivos marcados: {quais}. Quem já "
                                            "recebeu o aviso não recebe de novo. Deixe o computador ligado e este "
                                            "programa fechado nesses horários.", text_color=SUCESSO)
            self.botao_cancelar.pack(side="left", padx=8)
        else:
            if not self.linhas:
                self._adicionar_horario("09:00")
            self.info_agenda.configure(text="Ainda não agendado: a fila só é enviada quando você clicar no botão.",
                                       text_color=SUAVE)
            self.botao_cancelar.pack_forget()

    def _avisar_dashboard(self):
        """Em segundo plano: o painel da Tudü mostra o histórico e o horário agendado. Falha aqui não atrapalha nada."""
        def enviar():
            try:
                fila_do_dia.sincronizar_com_o_dashboard()
            except Exception as erro:
                self.fila.put(("log", f"O painel não recebeu o histórico dos disparos: {erro}", AVISO))
        threading.Thread(target=enviar, daemon=True).start()

    def _avisar_execucao(self):
        try:
            fila_do_dia.avisar_execucao(self.execucao)
        except Exception as erro:
            self._escrever(f"O painel não recebeu o resultado deste disparo: {erro}", AVISO)

    def _historico(self) -> list:
        return fila_do_dia.historico_das_execucoes(datetime.now(), fila_do_dia.horarios_agendados())

    def _mostrar_ultimo(self):
        """Resumo do envio automático mais recente. Atualiza a cada minuto, sem travar a tela."""
        if not self.automatico:
            linhas = self._historico()
            if linhas:
                u = linhas[0]
                hoje = f"{datetime.now():%Y-%m-%d}"
                quando = "Hoje" if u["dia"] == hoje else datetime.strptime(u["dia"], "%Y-%m-%d").strftime("%d/%m")
                resultado = u["resultado"]
                numeros = (f": {u['enviados']} enviado(s), {u['conferir']} a conferir, {u['falhas']} falha(s)"
                           if resultado in ("ok", "parcial", "falhou") else "")
                aviso = " Envie a fila pelo botão." if resultado in ("nao_rodou", "falhou", "interrompido", "erro") else ""
                cor = SUCESSO if resultado in fila_do_dia.RESULTADOS_BONS else (
                    SUAVE if resultado == "aguardando" else PERIGO if resultado != "parcial" else AVISO)
                self.info_ultimo.configure(
                    text=f"Último envio automático ({quando} {u['hora']}): "
                         f"{fila_do_dia.RESULTADOS_DA_EXECUCAO[resultado]}{numeros}.{aviso}", text_color=cor)
            else:
                self.info_ultimo.configure(text="Nenhum envio automático ainda.", text_color=SUAVE)
            self.after(60000, self._mostrar_ultimo)

    def _abrir_historico(self):
        janela = ctk.CTkToplevel(self)
        janela.title("Histórico dos disparos automáticos")
        janela.geometry("860x440")
        janela.configure(fg_color=FUNDO)
        janela.after(200, janela.lift)
        ctk.CTkLabel(janela, text="Um dia sem linha verde é um dia para enviar a fila pelo botão.",
                     font=self.fonte(13), text_color=SUAVE).pack(anchor="w", padx=18, pady=(14, 6))
        tabela = ttk.Treeview(janela, columns=("dia", "hora", "resultado", "enviados", "conferir", "falhas", "detalhe"),
                              show="headings", style="Fila.Treeview")
        for coluna, titulo, largura in (("dia", "Dia", 90), ("hora", "Hora", 55), ("resultado", "Resultado", 140),
                                        ("enviados", "Enviados", 70), ("conferir", "A conferir", 75),
                                        ("falhas", "Falhas", 60), ("detalhe", "Detalhe", 340)):
            tabela.heading(coluna, text=titulo, anchor="w")
            tabela.column(coluna, width=largura, anchor="w", stretch=coluna == "detalhe")
        tabela.tag_configure("ruim", foreground=PERIGO)
        tabela.tag_configure("bom", foreground=SUCESSO)
        tabela.pack(fill="both", expand=True, padx=18, pady=(0, 14))
        linhas = self._historico()
        for e in linhas:
            dia = datetime.strptime(e["dia"], "%Y-%m-%d").strftime("%d/%m/%Y")
            ruim = e["resultado"] in ("nao_rodou", "falhou", "interrompido", "erro")
            tabela.insert("", "end", values=(dia, e["hora"], fila_do_dia.RESULTADOS_DA_EXECUCAO[e["resultado"]],
                                             e["enviados"], e["conferir"], e["falhas"], e["detalhe"]),
                          tags=("ruim" if ruim else "bom" if e["resultado"] in fila_do_dia.RESULTADOS_BONS | {"ok"} else ""))
        if not linhas:
            ctk.CTkLabel(janela, text="Ainda não há envios automáticos.", text_color=SUAVE).place(relx=0.5, rely=0.5,
                                                                                               anchor="center")

    def _abrir_comunidade(self):
        """Nome e liga/desliga da comunidade de prestadores, mais dois botões de apoio (conferir e enviar agora)."""
        com = fila_do_dia.configuracao()["comunidade"]
        janela = ctk.CTkToplevel(self)
        janela.title("Comunidade de prestadores")
        janela.geometry("560x540")
        janela.configure(fg_color=FUNDO)
        janela.after(200, janela.lift)
        ctk.CTkLabel(janela, text="Novos pedidos na comunidade do WhatsApp", font=self.fonte(15, titulo=True),
                     anchor="w").pack(fill="x", padx=18, pady=(14, 2))
        ctk.CTkLabel(janela, text="Cada pedido novo vai uma vez, com o link para o prestador se candidatar. "
                     "O número deste robô precisa ser administrador da comunidade.", font=self.fonte(12), text_color=SUAVE,
                     anchor="w", justify="left", wraplength=520).pack(fill="x", padx=18)
        ctk.CTkLabel(janela, text="Nome da comunidade (igual ao do WhatsApp)", font=self.fonte(12), anchor="w").pack(
            fill="x", padx=18, pady=(12, 0))
        nome = ctk.CTkEntry(janela)
        nome.insert(0, com["nome"])
        nome.pack(fill="x", padx=18)
        ctk.CTkLabel(janela, text="Link de convite (só como registro)", font=self.fonte(12), anchor="w").pack(
            fill="x", padx=18, pady=(8, 0))
        link = ctk.CTkEntry(janela)
        link.insert(0, com["link"])
        link.pack(fill="x", padx=18)
        ligada = ctk.CTkSwitch(janela, text="Enviar pedidos novos junto com o envio automático")
        if com["ligada"]:
            ligada.select()
        ligada.pack(anchor="w", padx=18, pady=(12, 0))
        resposta = ctk.CTkLabel(janela, text="", font=self.fonte(12), anchor="w", justify="left", wraplength=520)

        def salvar():
            fila_do_dia.salvar_comunidade(nome.get(), link.get(), bool(ligada.get()))
            resposta.configure(text="Salvo.", text_color=SUCESSO)

        def conferir():
            salvar()
            if not nome.get().strip():
                resposta.configure(text="Escreva o nome da comunidade.", text_color=AVISO)
                return
            resposta.configure(text="Abrindo a comunidade no WhatsApp. Nada será enviado.", text_color=SUAVE)
            self.tarefas.put(("comunidade_abrir",))

        def enviar_agora():
            salvar()
            if not fila_do_dia.comunidade_pronta():
                resposta.configure(text="Escreva o nome e ligue a chave acima.", text_color=AVISO)
                return
            if self.ocupado:
                resposta.configure(text="Espere o envio atual terminar.", text_color=AVISO)
                return
            if not self._horario_ok():
                return
            if messagebox.askyesno("Enviar agora", "Enviar à comunidade os pedidos novos que ainda não foram?"):
                self._travar(True)
                self.tarefas.put(("comunidade",))
                resposta.configure(text="Enviando. Acompanhe pelo registro do programa.", text_color=SUAVE)

        def situacao_da_tarefa():
            ligada_no_windows = fila_do_dia.comunidade_agendada()
            estado.configure(text="✔ Conferindo pedidos novos a cada 10 minutos, das 8h às 22h." if ligada_no_windows
                             else "A conferência a cada 10 minutos está desligada.",
                             text_color=SUCESSO if ligada_no_windows else SUAVE)

        def ligar_tarefa():
            if not nome.get().strip():
                resposta.configure(text="Escreva o nome da comunidade.", text_color=AVISO)
                return
            ligada.select()
            salvar()
            try:
                fila_do_dia.agendar_comunidade()
            except Exception as erro:
                resposta.configure(text=str(erro), text_color=PERIGO)
                return
            situacao_da_tarefa()

        def desligar_tarefa():
            try:
                fila_do_dia.cancelar_comunidade()
            except Exception as erro:
                resposta.configure(text=str(erro), text_color=PERIGO)
                return
            situacao_da_tarefa()

        tarefa = ctk.CTkFrame(janela, fg_color="transparent")
        tarefa.pack(fill="x", padx=18, pady=(14, 0))
        self._botao(tarefa, "Ligar a cada 10 min", ligar_tarefa, height=32, width=160).pack(side="left")
        self._botao(tarefa, "Desligar", desligar_tarefa, height=32, width=90).pack(side="left", padx=8)
        estado = ctk.CTkLabel(janela, text="", font=self.fonte(12), anchor="w", justify="left", wraplength=520)
        estado.pack(fill="x", padx=18, pady=(4, 0))
        situacao_da_tarefa()

        botoes = ctk.CTkFrame(janela, fg_color="transparent")
        botoes.pack(fill="x", padx=18, pady=(14, 4))
        self._botao(botoes, "Salvar", salvar, height=32, width=90).pack(side="left")
        self._botao(botoes, "Conferir (não envia)", conferir, height=32, width=160).pack(side="left", padx=8)
        self._botao(botoes, "Enviar agora", enviar_agora, height=32, width=120).pack(side="left")
        resposta.pack(fill="x", padx=18, pady=(6, 0))

    def _mostrar_chave(self):
        """Reconfere a cada 2 s, para o aviso mudar assim que o robo.json for salvo no Bloco de Notas."""
        texto, cor, botao = {
            "salva": ("✔ Chave salva", SUCESSO, "Editar chave"),
            "falta": ("Sem chave", AVISO, "Configurar acesso"),
            "erro": ("robo.json com erro", PERIGO, "Corrigir acesso"),
        }[fila_do_dia.estado_da_chave()]
        if self.info_chave.cget("text") != texto:
            self.info_chave.configure(text=texto, text_color=cor)
            self.botao_acesso.configure(text=botao)
        self.after(2000, self._mostrar_chave)

    def _configurar_acesso(self):
        subprocess.Popen(["notepad.exe", str(fila_do_dia.arquivo_de_configuracao())])

    def _agendar(self):
        motivos = self._motivos_marcados()
        if motivos == []:
            messagebox.showwarning("Nenhum motivo", "Marque ao menos um motivo para o envio automático.")
            return
        try:
            agenda = self._agenda_digitada()
            texto_teto = self.teto.get().strip()
            if not texto_teto.isdigit() or int(texto_teto) < 1:
                raise RuntimeError("O máximo por dia precisa ser um número maior que zero.")
            fila_do_dia.salvar_motivos(motivos)
            fila_do_dia.agendar_varios([l["hora"] for l in agenda])
            fila_do_dia.salvar_agenda(agenda, int(texto_teto))
        except Exception as erro:
            messagebox.showerror("Não agendou", str(erro))
            return
        self._mostrar_agendamento()
        self._avisar_dashboard()
        self._escrever(f"Agendado: todo dia às {', '.join(fila_do_dia.horarios_agendados())}, no máximo "
                       f"{int(texto_teto)} mensagens por dia.", SUCESSO)

    def _cancelar_agendamento(self):
        try:
            fila_do_dia.cancelar_agendamento()
        except Exception as erro:
            messagebox.showerror("Não cancelou", str(erro))
            return
        self._mostrar_agendamento()
        self._avisar_dashboard()
        self._escrever("Agendamento cancelado.", AVISO)

    def _sem_chamados_recentes(self, contatos):
        if self.fila_de_teste:
            return list(contatos)
        travados, _ = fila_do_dia.bloqueios(contatos, self.historico.recebidos(), datetime.now())
        return [c for i, c in enumerate(contatos) if i not in travados]

    def _rodar_comunidade(self):
        """Só os pedidos novos para a comunidade; fecha em seguida, sem contar como disparo da fila."""
        self._escrever(f"Comunidade: conferindo pedidos novos ({datetime.now():%H:%M}).")
        if not self._comunidade_depois():
            self._sair()

    def _rodar_automatico(self):
        """Sem ninguém na frente: nada de janelas de pergunta; tudo vai para o log do dia."""
        self._escrever(f"Execução automática de {datetime.now():%d/%m/%Y %H:%M}.")
        self.execucao = fila_do_dia.iniciar_execucao()
        try:
            fila_do_dia.sincronizar_com_o_dashboard()  # o painel fica sabendo do horário e do disparo em andamento
        except Exception as erro:
            self._escrever(f"O painel não recebeu o horário e o início deste disparo: {erro}", AVISO)
        lote, motivo = [], ("nada", "")
        try:
            if not fila_do_dia.dentro_do_horario():
                self._escrever("Fora do horário de envio (segunda a sábado, 8h às 20h, sem feriados). Nada enviado.", AVISO)
                motivo = ("fora_do_horario", "Segunda a sábado, 8h às 20h, sem feriados.")
            else:
                cfg = fila_do_dia.configuracao()
                self._aplicar_fila(*fila_do_dia.buscar(cfg))
                escolhidos = [fila_do_dia.com_anexo(c, self.anexos)
                              for c in fila_do_dia.filtrar_por_motivo(self.contatos_fila, cfg["motivos"])]
                linha = fila_do_dia.linha_da_agenda(datetime.now(), cfg["agenda"])
                maximo = cfg["limite"]
                if linha:
                    escolhidos = fila_do_dia.filtrar_por_nivel(escolhidos, linha["nivel"])
                    maximo = linha["max"] or maximo
                    self._escrever(f"Horário das {linha['hora']}: {fila_do_dia.NIVEIS[linha['nivel']].lower()}, "
                                   f"até {maximo} mensagens.")
                restante = cfg["teto_diario"] - self.historico.enviados_hoje()
                if restante <= 0:
                    self._escrever(f"Teto de {cfg['teto_diario']} mensagens por dia atingido. Nada enviado agora.", AVISO)
                    motivo = ("nada", f"Teto diário de {cfg['teto_diario']} mensagens atingido.")
                else:
                    candidatos = self._sem_chamados_recentes(fila_do_dia.ordenar_por_prioridade(escolhidos))
                    lote = candidatos[:min(maximo, restante)]
                    self._escrever(f"{len(candidatos)} na fila deste horário; saem {len(lote)} "
                                   f"(máximo {maximo}, faltam {restante} para o teto de hoje).", SUAVE)
                    if not lote:
                        self._escrever("Ninguém novo para chamar neste horário.", SUCESSO)
        except Exception as erro:
            self._escrever(str(erro), PERIGO)
            motivo = ("erro", str(erro))
        if lote:
            self.lote_automatico = len(lote)
            self._iniciar(lote, teste=False, texto="", video=None)
        else:
            fila_do_dia.finalizar_execucao(self.execucao, *motivo[:1], detalhe=motivo[1])
            self._avisar_execucao()
            if not self._comunidade_depois():
                self.after(5000, self._sair)

    def _comunidade_depois(self) -> bool:
        """No envio automático, depois da fila vêm os pedidos novos da comunidade. True se isso foi iniciado."""
        self.comunidade_feita = True
        try:
            if not fila_do_dia.comunidade_pronta():
                return False
        except Exception:
            return False
        self.parar.clear()
        self._travar(True)
        self.tarefas.put(("comunidade",))
        return True

    def _fechar_execucao(self):
        """Resultado do envio automático para o histórico, depois que o último contato foi tratado."""
        c, total = self.contagem, self.lote_automatico
        if c["enviado"] == total and total:
            resultado = "ok"
        elif c["enviado"] + c["conferir"]:
            resultado = "parcial"
        else:
            resultado = "falhou"
        detalhe = "" if resultado == "ok" else self.ultimo_problema
        fila_do_dia.finalizar_execucao(self.execucao, resultado, c["enviado"], c["conferir"], c["falhou"], detalhe)
        self._avisar_execucao()

    # ============================================================ envio

    def _pronto(self) -> bool:
        texto = self._texto()
        anexo = Path(self.video) if self.video else None
        if not texto:
            messagebox.showwarning("Falta a mensagem", "Escreva a mensagem ou escolha um modelo.")
            return False
        if anexo and not anexo.exists():
            messagebox.showwarning("Arquivo não encontrado", "Anexe o arquivo de novo ou clique em Remover anexo.")
            return False
        fala_em_video = "vídeo" in texto.lower()
        fala_em_imagem = "na imagem" in texto.lower()
        e_imagem = anexo is not None and anexo.suffix.lower() in IMAGENS
        if not anexo and (fala_em_video or fala_em_imagem):
            aviso = "A mensagem fala em vídeo ou imagem, mas não há anexo."
        elif e_imagem and fala_em_video:
            aviso = "Você anexou uma imagem, mas a mensagem fala em vídeo."
        else:
            return True
        return messagebox.askyesno("Conferir mensagem", f"{aviso} Enviar assim mesmo?")

    def _enviar_teste(self):
        numero = dados.formatar_telefone(self.numero_teste.get())
        if not numero:
            messagebox.showwarning("Número inválido", "Digite o DDD e o número, por exemplo 31 99999-0000.")
            return
        if self._pronto():
            self._iniciar([dados.Contato(self.nome_teste.get().strip(), numero)], teste=True)

    def _limite(self):
        try:
            limite = int(self.limite.get())
            assert limite > 0
            return limite
        except (ValueError, AssertionError):
            messagebox.showwarning("Máximo inválido", "Informe um número maior que zero em 'Máximo desta vez'.")

    def _horario_ok(self) -> bool:
        if fila_do_dia.dentro_do_horario():
            return True
        messagebox.showwarning("Fora do horário", "A fila só é enviada de segunda a sábado, das 8h às 20h, e nunca em feriado.")
        return False

    def _enviar(self):
        if self.aba == ABA_FILA:
            self._enviar_fila()
        else:
            self._enviar_lista()

    def _enviar_fila(self):
        if not self.contatos_fila:
            messagebox.showinfo("Fila vazia", "Clique em Atualizar fila.")
            return
        if not self._marcados():
            messagebox.showinfo("Nada selecionado", "Marque um motivo ou uma pessoa na lista.")
            return
        limite = self._limite()
        if not limite or not self._horario_ok():
            return
        pendentes = self._sem_chamados_recentes(self._marcados())
        if not pendentes:
            messagebox.showinfo("Nada a enviar", "Todos os selecionados já foram chamados nos últimos dias.")
            return
        lote = pendentes[:limite]
        try:
            teto = fila_do_dia.configuracao()["teto_diario"]
        except RuntimeError:
            teto = fila_do_dia.TETO_DIARIO
        hoje = self.historico.enviados_hoje()
        if hoje + len(lote) > teto and not messagebox.askyesno(
                "Passa do máximo do dia",
                f"Hoje já saíram {hoje} mensagens e o máximo por dia é {teto}.\nEste envio ({len(lote)}) passa "
                f"{hoje + len(lote) - teto} do máximo. Muito volume de uma vez aumenta o risco de bloqueio do número.\n\n"
                "Enviar mesmo assim?"):
            return
        if messagebox.askyesno("Confirmar envio", f"Enviar agora para {len(lote)} pessoa(s) selecionada(s)?"
                               + ("\nModo de teste ligado." if self.fila_de_teste else "")):
            self._iniciar(lote, teste=False, texto="", video=None)

    def _enviar_lista(self):
        if not self.contatos:
            messagebox.showwarning("Falta a lista", "Escolha a planilha no passo 2.")
            return
        por_pessoa = self._modo_fila()
        if por_pessoa:
            if self.video and not Path(self.video).exists():
                messagebox.showwarning("Arquivo não encontrado", "Anexe o arquivo de novo ou clique em Remover anexo.")
                return
            if not self._horario_ok():
                return
        elif not self._pronto():
            return
        limite = self._limite()
        if not limite:
            return
        fila = self.contatos
        if por_pessoa:
            fila = self._sem_chamados_recentes(fila)
        elif self.pular.get():
            feitos = self.historico.ja_enviados(self.publico["id"], self._chave_envio(self._texto(), self.video))
            fila = [c for c in fila if c.numero not in feitos]
        if not fila:
            messagebox.showinfo("Nada a enviar", "Todos dessa lista já receberam este envio.")
            return
        lote = fila[:limite]
        if por_pessoa:
            mensagem = "a da planilha, uma por pessoa"
        else:
            mensagem = "escrita por você" if self.seletor_modo.get() == MODO_LIVRE else self.lista_modelos.get()
        anexo = Path(self.video).name if self.video else "nenhum (só texto)"
        sobra = f"\n{len(fila) - len(lote)} ficam para a próxima vez." if len(fila) > len(lote) else ""
        if messagebox.askyesno("Confirmar envio", f"Mensagem: {mensagem}\nAnexo: {anexo}\n\n"
                               f"Enviar agora para {len(lote)} contato(s)?{sobra}"):
            self._iniciar(lote, teste=False)

    def _iniciar(self, lote, teste, texto=None, video=""):
        self.parar.clear()
        self._travar(True)
        self.barra.set(0)
        self.info_pendentes.configure(text=f"Pendentes de envio: {len(lote)}  ·  enviadas: 0")
        # Copia o que está na tela: o envio não muda se alguém mexer depois. A fila do dia vai sem texto nem anexo da tela.
        texto = self._texto() if texto is None else texto
        video = self.video if video == "" else video
        self.tarefas.put((lote, teste, self.publico["id"], texto, video))

    def _trabalhador(self):
        while True:
            tarefa = self.tarefas.get()
            if tarefa is None:
                self.zap.fechar()
                return
            try:
                if tarefa == ("comunidade",):
                    self._postar_na_comunidade()
                elif tarefa == ("comunidade_abrir",):
                    self._conferir_comunidade()
                else:
                    self._disparar(*tarefa)
            except Cancelado:
                self.fila.put(("log", "Envio interrompido.", AVISO))
            except Exception as erro:
                self.fila.put(("log", str(erro), PERIGO))
            self.fila.put(("fim",))

    def _conferir_comunidade(self):
        """Só abre o grupo e diz o nome que achou. Serve para validar o nome antes de ligar o envio."""
        com = fila_do_dia.configuracao()["comunidade"]
        self.zap.abrir()
        titulo = self.zap.abrir_grupo(com["nome"], com["link"])
        self.fila.put(("log", f'Comunidade encontrada: "{titulo}". Nada foi enviado.', SUCESSO))

    def _postar_na_comunidade(self):
        """Posta no grupo os pedidos novos que o servidor ainda não registrou como enviados."""
        cfg = fila_do_dia.configuracao()
        if not fila_do_dia.comunidade_pronta(cfg):
            return
        if not fila_do_dia.dentro_do_horario(ate=fila_do_dia.ATE_QUE_HORAS_COMUNIDADE):
            self.fila.put(("log", "Comunidade: fora do horário de envio. Fica para a próxima.", AVISO))
            return
        pedidos = fila_do_dia.buscar_comunidade(cfg)
        if pedidos is None:
            self.fila.put(("log", "Comunidade: o servidor não liberou o envio (COMUNIDADE_ATIVA desligada).", AVISO))
            return
        if not pedidos:
            self.fila.put(("log", "Comunidade: nenhum pedido novo para postar.", SUAVE))
            return
        com = cfg["comunidade"]
        self.zap.abrir()
        # Se o grupo não abre, o problema é da tela e não do pedido: para aqui, sem contar falha em nenhum.
        self.zap.abrir_grupo(com["nome"], com["link"])
        enviados = erros = 0
        pausas = []
        for posicao, pedido in enumerate(pedidos, start=1):
            if self.parar.is_set():
                raise Cancelado()
            self.fila.put(("log", f"Comunidade: pedido {pedido['id_pedido']} ({posicao} de {len(pedidos)})", SUAVE))
            try:
                status = self.zap.enviar_no_grupo(com["nome"], com["link"], pedido["mensagem"])
            except Cancelado:
                raise
            except Exception as erro:
                status = "erro"
                self.fila.put(("log", f"Comunidade: não consegui postar o pedido {pedido['id_pedido']}: "
                                      f"{str(erro).splitlines()[0] if str(erro) else type(erro).__name__}", PERIGO))
                self.zap.salvar_diagnostico()
            try:
                fila_do_dia.devolver_comunidade(cfg, pedido["id_pedido"], status)
            except Exception as erro:
                self.fila.put(("log", f"O dashboard não foi avisado do pedido {pedido['id_pedido']}: {erro}", AVISO))
            if status == "enviado":
                enviados, erros = enviados + 1, 0
            elif status == "erro":
                erros += 1
            if erros >= 2:
                raise RuntimeError("Comunidade: parei após 2 erros seguidos.")
            if posicao < len(pedidos):
                pausa = dados.proxima_pausa(pausas)
                pausas.append(pausa)
                if self.parar.wait(pausa):
                    raise Cancelado()
        self.fila.put(("log", f"Comunidade: {enviados} de {len(pedidos)} pedido(s) postado(s).",
                       SUCESSO if enviados == len(pedidos) else AVISO))

    def _disparar(self, lote, teste, publico, texto, video):
        self.zap.abrir()
        enviados = falhas = seguidas = problemas = 0
        pausas = []
        for posicao, contato in enumerate(lote, start=1):
            if self.parar.is_set():
                raise Cancelado()
            rotulo = f"{contato.nome or 'Sem nome'} ({contato.numero})"
            self.fila.put(("log", f"Enviando {posicao} de {len(lote)}: {rotulo}", SUAVE))
            detalhe = ""
            try:
                if contato.mensagem and not fila_do_dia.dentro_do_horario():
                    self.fila.put(("log", "Passou do horário de envio. O restante fica para amanhã.", AVISO))
                    return
                mensagem = contato.mensagem or dados.montar_mensagem(texto, contato.nome)
                arquivo = video
                if contato.anexo:
                    midia = dados.arquivo_de_midia(contato.anexo)
                    if not midia.is_file():
                        # Sem o vídeo, a mensagem não faz sentido: fica para a próxima, sem registrar nada.
                        falhas += 1
                        self.fila.put(("log", f"Não enviei para {rotulo}: falta o arquivo midias\\{midia.name}.", PERIGO))
                        self.fila.put(("resultado", contato.numero, contato.situacao, "sem anexo"))
                        continue
                    arquivo = str(midia)
                status = self.zap.enviar(contato.numero, mensagem, arquivo)
            except Cancelado:
                raise
            except NumeroInvalido as erro:
                status, detalhe = "número inválido", str(erro)
            except Exception as erro:
                status, detalhe = "erro", str(erro).splitlines()[0] if str(erro) else type(erro).__name__
                pasta = self.zap.salvar_diagnostico()
                if pasta:
                    self.fila.put(("log", f"Diagnóstico salvo em {pasta}", SUAVE))
            if status == "não confirmado":
                self.zap.salvar_diagnostico()
            if not teste:
                chave = f"fila {contato.situacao}" if contato.mensagem and not video else self._chave_envio(texto, video)
                self.historico.registrar(contato.publico or publico, contato, chave, status, detalhe)
                if contato.situacao:
                    self.fila.put(("resultado", contato.numero, contato.situacao, status))
                    try:
                        fila_do_dia.devolver(fila_do_dia.configuracao(), contato, status)
                    except Exception as erro:
                        self.fila.put(("log", f"O dashboard não foi avisado: {erro}", AVISO))

            if status == "enviado":
                enviados, seguidas = enviados + 1, 0
                self.fila.put(("log", f"Enviado para {rotulo}", SUCESSO))
            elif status == "não confirmado":
                seguidas += 1
                problemas += 1
                self.fila.put(("log", f"Não deu para confirmar {rotulo}. Confira no WhatsApp.", AVISO))
            else:
                falhas += 1
                seguidas = seguidas + 1 if status == "erro" else 0
                problemas += status == "erro"
                self.fila.put(("log", f"Falhou {rotulo}: {detalhe or status}", PERIGO))
            self.fila.put(("barra", posicao / len(lote), posicao, len(lote), enviados, falhas))

            if not self.zap.aberto():
                raise RuntimeError("A janela do Chrome foi fechada.")
            if seguidas >= 3:
                raise RuntimeError("Parei após 3 problemas seguidos. O WhatsApp pode ter mudado o layout.")
            if posicao >= 6 and problemas / posicao >= 0.5:
                raise RuntimeError(f"Parei: {problemas} de {posicao} envios deram problema. Pode ser bloqueio ou "
                                   "restrição do número. Confira o WhatsApp antes de continuar.")
            if posicao < len(lote):
                pausa = dados.proxima_pausa(pausas)
                pausas.append(pausa)
                self.fila.put(("log", f"Próximo envio em {pausa:.0f} s...", SUAVE))
                if self.parar.wait(pausa):
                    raise Cancelado()
        nao_confirmados = len(lote) - enviados - falhas
        self.fila.put(("log", f"{'Teste' if teste else 'Envio'} concluído: {enviados} enviado(s), {nao_confirmados} a conferir, {falhas} falha(s).",
                       SUCESSO if enviados == len(lote) else AVISO))

    def _parar(self):
        self.parar.set()
        self.botao_parar.configure(state="disabled")
        self._escrever("Parando assim que o passo atual terminar...", AVISO)

    def _travar(self, ocupado):
        self.ocupado = ocupado
        for item in self.travaveis:
            item.configure(state="disabled" if ocupado else "normal")
        self.botao_parar.configure(state="normal" if ocupado else "disabled")
        if not ocupado and self.fila_carregada:  # o laço acima reabilita tudo: refaz as travas com o que acabou de sair
            self._aplicar_travas()
            self._preencher_tabela()
        self.botao_teste.configure(text="Enviando..." if ocupado else "Enviar teste")
        self.botao_enviar.configure(text=self._texto_do_botao())

    def _escrever(self, texto, cor=SUAVE):
        if cor == PERIGO:
            self.ultimo_problema = texto.splitlines()[0] if texto else ""
        self.log.configure(state="normal")
        self.log.insert("end", texto + "\n", cor)
        if self.automatico:
            pasta = dados.pasta_do_programa() / "registros"
            pasta.mkdir(exist_ok=True)
            with open(pasta / f"fila-{datetime.now():%Y-%m-%d}.log", "a", encoding="utf-8") as f:
                f.write(f"{datetime.now():%H:%M:%S} {texto}\n")
        self.log.see("end")
        self.log.configure(state="disabled")

    def _ler_fila(self):
        while not self.fila.empty():
            item = self.fila.get()
            if item[0] == "log":
                self._escrever(item[1], item[2])
            elif item[0] == "resultado":
                self._marcar_resultado(*item[1:])
                self.contagem[{"enviado": "enviado", "não confirmado": "conferir"}.get(item[3], "falhou")] += 1
            elif item[0] == "fila_ok":
                self._fim_da_busca()
                self._aplicar_fila(*item[1:])
            elif item[0] == "fila_erro":
                self._fim_da_busca()
                self._escrever(item[1], PERIGO)
                if not self.contatos_fila:
                    self._avisar_vazio(item[1])
            elif item[0] == "barra":
                self.barra.set(item[1])
                feitas, total, enviadas, falhas = item[2], item[3], item[4], item[5]
                self.info_pendentes.configure(
                    text=f"Pendentes de envio: {total - feitas}  ·  processadas {feitas} de {total}  ·  "
                         f"enviadas {enviadas}  ·  a conferir {feitas - enviadas - falhas}  ·  falhas {falhas}")
            elif item[0] == "fim":
                self._travar(False)
                self._escrever("Pronto. Já pode enviar de novo.", SUAVE)
                if self.automatico and not self.comunidade_feita:
                    self._fechar_execucao()
                    if not self._comunidade_depois():
                        self.after(10000, self._sair)
                elif self.automatico:
                    self.after(10000, self._sair)
        self.after(150, self._ler_fila)

    def _sair(self):
        if self.ocupado and not self.automatico and not messagebox.askyesno("Envio em andamento", "Fechar agora interrompe o envio. Fechar?"):
            return
        self.parar.set()
        self.withdraw()
        self.zap.fechar()
        self.destroy()


def autoteste():
    """TuduDisparador.exe --autoteste: confere tela e Chrome neste computador, sem enviar nada."""
    saida = dados.pasta_do_programa() / "registros" / "autoteste.txt"
    saida.parent.mkdir(exist_ok=True)
    try:
        from selenium import webdriver
        app = App()
        app.update()
        app.destroy()
        opcoes = webdriver.ChromeOptions()
        opcoes.add_argument("--headless=new")
        navegador = webdriver.Chrome(options=opcoes)
        versao = navegador.capabilities["browserVersion"]
        navegador.quit()
        saida.write_text(f"OK. Tela e Chrome {versao} funcionando.", encoding="utf-8")
    except Exception as erro:
        saida.write_text(f"FALHOU: {erro!r}", encoding="utf-8")


def main():
    if "--autoteste" in sys.argv:
        return autoteste()
    lote, comunidade = "--fila-do-dia" in sys.argv, "--comunidade" in sys.argv
    ocupado = fila_do_dia.ja_tem_outro_aberto()
    for _ in range(40):  # um lote espera até 10 min a postagem da comunidade (ou o lote anterior) terminar
        if not (ocupado and lote):
            break
        time.sleep(15)
        ocupado = fila_do_dia.ja_tem_outro_aberto()
    if ocupado and (lote or comunidade):
        return  # sem brigar pelo Chrome: fica para a próxima
    if comunidade and not fila_do_dia.ha_pedido_para_a_comunidade():
        return
    try:
        App(automatico=lote or comunidade, so_comunidade=comunidade).mainloop()
    except ValueError as erro:
        messagebox.showerror("Disparador Tudü", str(erro))


if __name__ == "__main__":
    main()
