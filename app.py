"""Disparador Tudü: envia mensagens, com vídeo ou imagem opcional, pelo WhatsApp Web."""
import hashlib
import os
import queue
import subprocess
import sys
import threading
from datetime import datetime
from pathlib import Path
from tkinter import filedialog, messagebox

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
    def __init__(self, automatico=False):
        super().__init__(fg_color=FUNDO)
        self.automatico = automatico  # aberto pelo agendamento do Windows: envia sem perguntar e fecha
        ctk.set_appearance_mode("light")
        self.title("Disparador Tudü")
        self.geometry("1040x640")
        self.minsize(900, 560)
        self.after(200, lambda: self.state("zoomed"))

        self.publicos = dados.carregar_modelos()
        self.publico = self.publicos[0]
        self.contatos = []
        self.fila_de_teste = False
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
        self.protocol("WM_DELETE_WINDOW", self._sair)
        self.after(150, self._ler_fila)
        self._mostrar_chave()
        if automatico:
            self.after(1500, self._rodar_automatico)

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

        passos = ctk.CTkScrollableFrame(corpo, fg_color="transparent")
        passos.grid(row=0, column=0, sticky="nsew", padx=(0, 12))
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
        self.info_video = ctk.CTkLabel(linha, text="MP4, JPG ou PNG", font=self.fonte(12), text_color=SUAVE,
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

        # fila do dashboard
        c = self._cartao(passos, "Fila do dia (dashboard)")
        ctk.CTkLabel(c, text="Busca quem precisa de atenção hoje, cada um com a mensagem pronta.", font=self.fonte(12),
                     text_color=SUAVE, anchor="w").pack(fill="x", padx=18)
        linha = ctk.CTkFrame(c, fg_color="transparent")
        linha.pack(fill="x", padx=18, pady=(8, 8))
        self._botao(linha, "Buscar fila agora", self._buscar_fila).pack(side="left")
        self.botao_acesso = self._botao(linha, "Configurar acesso", self._configurar_acesso)
        self.botao_acesso.pack(side="left", padx=8)
        self.info_chave = ctk.CTkLabel(linha, text="", font=self.fonte(12, titulo=True))
        self.info_chave.pack(side="left")
        linha = ctk.CTkFrame(c, fg_color="transparent")
        linha.pack(fill="x", padx=18, pady=(0, 14))
        self.horario = ctk.CTkEntry(linha, width=70, height=38, corner_radius=12, border_color=BORDA)
        self.horario.insert(0, "09:00")
        self.horario.pack(side="left")
        self._botao(linha, "Agendar todo dia", self._agendar).pack(side="left", padx=8)
        self._botao(linha, "Cancelar agendamento", self._cancelar_agendamento).pack(side="left")

        # ---- lado direito: prévia, envio e andamento
        lado.grid_columnconfigure(0, weight=1)
        lado.grid_rowconfigure(0, weight=3)
        lado.grid_rowconfigure(4, weight=2)
        previa = ctk.CTkFrame(lado, fg_color="#efeae2", corner_radius=18)
        previa.grid(row=0, column=0, sticky="nsew")
        self.titulo_previa = ctk.CTkLabel(previa, text="", font=self.fonte(13, titulo=True), text_color=TINTA)
        self.titulo_previa.pack(anchor="w", padx=16, pady=(10, 4))
        balao = ctk.CTkFrame(previa, fg_color="#d9fdd3", corner_radius=14)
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
        self.limite.insert(0, "50")
        self.limite.pack(side="right")
        ctk.CTkLabel(opcoes, text="Máximo desta vez", font=self.fonte(12), text_color=TINTA).pack(
            side="right", padx=6)

        acoes = ctk.CTkFrame(lado, fg_color="transparent")
        acoes.grid(row=2, column=0, sticky="ew", pady=2)
        self.botao_enviar = self._botao(acoes, "Enviar para a lista", self._enviar_lista, principal=True, height=46)
        self.botao_enviar.pack(side="left", fill="x", expand=True)
        self.botao_parar = ctk.CTkButton(acoes, text="Parar", width=90, height=46, corner_radius=14,
                                         fg_color=PERIGO, hover_color="#b71c1c", state="disabled",
                                         command=self._parar)
        self.botao_parar.pack(side="left", padx=(8, 0))

        self.barra = ctk.CTkProgressBar(lado, height=8, fg_color=BORDA)
        self.barra.set(0)
        self.barra.grid(row=3, column=0, sticky="ew", pady=6)
        self.log = ctk.CTkTextbox(lado, height=60, corner_radius=14, border_width=1, border_color=BORDA, fg_color=CARTAO,
                                  text_color=SUAVE, wrap="word", font=self.fonte(12))
        self.log.grid(row=4, column=0, sticky="nsew")
        for cor in (SUAVE, SUCESSO, AVISO, PERIGO):
            self.log.tag_config(cor, foreground=cor)
        self.log.configure(state="disabled")
        self._botao(lado, "Abrir relatórios", self._abrir_registros, height=28).grid(row=5, column=0, sticky="e", pady=(6, 0))

    # ============================================================ estado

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
        self.botao_enviar.configure(fg_color=cor, hover_color=escura)
        self.barra.configure(progress_color=cor)
        self.pular.configure(fg_color=cor, hover_color=escura)
        self.lista_modelos.configure(values=[m["nome"] for m in self.publico["modelos"]])
        self.lista_modelos.set(self.publico["modelos"][0]["nome"])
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
        exemplo = self.contatos[0].nome if self.contatos else "Maria"
        if self._modo_fila():
            titulo, texto = "Primeira mensagem da fila", self.contatos[0].mensagem
        else:
            titulo = f"Como o {self.publico['nome'].lower()} vai receber"
            texto = dados.montar_mensagem(self._texto(), exemplo)
        self.titulo_previa.configure(text=titulo)
        self.previa_texto.configure(state="normal")
        self.previa_texto.delete("1.0", "end")
        self.previa_texto.insert("1.0", texto)
        self.previa_texto.configure(state="disabled")
        if not self.video:
            rotulo = "Sem anexo: vai só o texto"
        elif Path(self.video).suffix.lower() in IMAGENS:
            rotulo = f"Imagem: {Path(self.video).name}"
        else:
            rotulo = f"▶  {Path(self.video).name}"
        self.previa_video.configure(text=rotulo)

    def _escolher_planilha(self):
        caminho = filedialog.askopenfilename(title="Planilha de contatos",
                                             filetypes=[("Planilhas", "*.xlsx *.xls *.csv")])
        if not caminho:
            return
        try:
            self.contatos, avisos = dados.ler_contatos(caminho)
            self.fila_de_teste = False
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
            filetypes=[("Vídeo ou imagem", "*.mp4 *.jpg *.jpeg *.png")])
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
        self.info_video.configure(text="MP4, JPG ou PNG", text_color=SUAVE)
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

    def _buscar_fila(self) -> bool:
        try:
            contatos, self.fila_de_teste = fila_do_dia.buscar(fila_do_dia.configuracao())
        except Exception as erro:
            self._escrever(str(erro), PERIGO)
            return False
        self.contatos = contatos
        clientes = sum(1 for c in contatos if c.publico == "cliente")
        resumo = f"Fila do dia: {len(contatos)} pessoa(s), {clientes} cliente(s) e {len(contatos) - clientes} prestador(es)."
        if self.fila_de_teste:
            resumo += " Modo de teste."
        self.info_lista.configure(text=resumo, text_color=SUCESSO)
        self._escrever(resumo, SUCESSO)
        self._atualizar_previa()
        return True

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
        try:
            fila_do_dia.agendar(self.horario.get().strip())
        except Exception as erro:
            messagebox.showerror("Não agendou", str(erro))
            return
        self._escrever(f"Agendado: todo dia às {self.horario.get().strip()} o robô busca a fila e envia.", SUCESSO)

    def _cancelar_agendamento(self):
        try:
            fila_do_dia.cancelar_agendamento()
        except Exception as erro:
            messagebox.showerror("Não cancelou", str(erro))
            return
        self._escrever("Agendamento cancelado.", AVISO)

    def _sem_chamados_recentes(self, contatos):
        if self.fila_de_teste:
            return list(contatos)
        recentes = self.historico.chamados_desde(fila_do_dia.DIAS_ENTRE_CONTATOS)
        return [c for c in contatos if c.numero not in recentes]

    def _rodar_automatico(self):
        """Sem ninguém na frente: nada de janelas de pergunta; tudo vai para o log do dia."""
        self._escrever(f"Execução automática de {datetime.now():%d/%m/%Y %H:%M}.")
        lote = []
        try:
            if not fila_do_dia.dentro_do_horario():
                self._escrever("Fora do horário de envio (segunda a sábado, 8h às 20h). Nada enviado.", AVISO)
            elif self._buscar_fila():
                lote = self._sem_chamados_recentes(self.contatos)[:fila_do_dia.configuracao()["limite"]]
                if not lote:
                    self._escrever("Ninguém novo para chamar hoje.", SUCESSO)
        except Exception as erro:
            self._escrever(str(erro), PERIGO)
        if lote:
            self._iniciar(lote, teste=False)
        else:
            self.after(5000, self._sair)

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

    def _enviar_lista(self):
        if not self.contatos:
            messagebox.showwarning("Falta a lista", "Escolha a planilha no passo 2.")
            return
        modo_fila = self._modo_fila()
        if modo_fila:
            if self.video and not Path(self.video).exists():
                messagebox.showwarning("Arquivo não encontrado", "Anexe o arquivo de novo ou clique em Remover anexo.")
                return
        elif not self._pronto():
            return
        try:
            limite = int(self.limite.get())
            assert limite > 0
        except (ValueError, AssertionError):
            messagebox.showwarning("Máximo inválido", "Informe um número maior que zero em 'Máximo desta vez'.")
            return
        fila = self.contatos
        if modo_fila:
            if not fila_do_dia.dentro_do_horario():
                messagebox.showwarning("Fora do horário", "A fila só é enviada de segunda a sábado, das 8h às 20h.")
                return
            fila = self._sem_chamados_recentes(fila)
        elif self.pular.get():
            feitos = self.historico.ja_enviados(self.publico["id"], self._chave_envio(self._texto(), self.video))
            fila = [c for c in fila if c.numero not in feitos]
        if not fila:
            messagebox.showinfo("Nada a enviar", "Todos dessa lista já receberam este envio.")
            return
        lote = fila[:limite]
        modelo = "mensagem escrita por você" if self.seletor_modo.get() == MODO_LIVRE else self.lista_modelos.get()
        if modo_fila:
            anexo = f"\nTodos recebem o anexo {Path(self.video).name}." if self.video else ""
            if messagebox.askyesno("Confirmar envio", f"Enviar a fila para {len(lote)} pessoa(s)?{anexo}"):
                self._iniciar(lote, teste=False)
        elif messagebox.askyesno(
                "Confirmar envio",
                f"Público: {self.publico['nome']}\nMensagem: {modelo}\nAnexo: {Path(self.video).name if self.video else 'nenhum (só texto)'}\n\n"
                f"Enviar agora para {len(lote)} contato(s)?"
                + (f"\n{len(fila) - len(lote)} ficam para a próxima vez." if len(fila) > len(lote) else "")):
            self._iniciar(lote, teste=False)

    def _iniciar(self, lote, teste):
        self.parar.clear()
        self._travar(True)
        self.barra.set(0)
        # Copia o que está na tela: o envio não muda se alguém mexer depois.
        self.tarefas.put((lote, teste, self.publico["id"], self._texto(), self.video))

    def _trabalhador(self):
        while True:
            tarefa = self.tarefas.get()
            if tarefa is None:
                self.zap.fechar()
                return
            try:
                self._disparar(*tarefa)
            except Cancelado:
                self.fila.put(("log", "Envio interrompido.", AVISO))
            except Exception as erro:
                self.fila.put(("log", str(erro), PERIGO))
            self.fila.put(("fim",))

    def _disparar(self, lote, teste, publico, texto, video):
        self.zap.abrir()
        enviados = falhas = seguidas = 0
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
                status = self.zap.enviar(contato.numero, mensagem, video)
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
                    try:
                        fila_do_dia.devolver(fila_do_dia.configuracao(), contato, status)
                    except Exception as erro:
                        self.fila.put(("log", f"O dashboard não foi avisado: {erro}", AVISO))

            if status == "enviado":
                enviados, seguidas = enviados + 1, 0
                self.fila.put(("log", f"Enviado para {rotulo}", SUCESSO))
            elif status == "não confirmado":
                seguidas += 1
                self.fila.put(("log", f"Não deu para confirmar {rotulo}. Confira no WhatsApp.", AVISO))
            else:
                falhas += 1
                seguidas = seguidas + 1 if status == "erro" else 0
                self.fila.put(("log", f"Falhou {rotulo}: {detalhe or status}", PERIGO))
            self.fila.put(("barra", posicao / len(lote)))

            if not self.zap.aberto():
                raise RuntimeError("A janela do Chrome foi fechada.")
            if seguidas >= 3:
                raise RuntimeError("Parei após 3 problemas seguidos. O WhatsApp pode ter mudado o layout.")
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
        self.botao_teste.configure(text="Enviando..." if ocupado else "Enviar teste")
        self.botao_enviar.configure(text="Enviando..." if ocupado else "Enviar para a lista")

    def _escrever(self, texto, cor=SUAVE):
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
            elif item[0] == "barra":
                self.barra.set(item[1])
            elif item[0] == "fim":
                self._travar(False)
                self._escrever("Pronto. Já pode enviar de novo.", SUAVE)
                if self.automatico:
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
    try:
        App(automatico="--fila-do-dia" in sys.argv).mainloop()
    except ValueError as erro:
        messagebox.showerror("Disparador Tudü", str(erro))


if __name__ == "__main__":
    main()
