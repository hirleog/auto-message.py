"""Automação do WhatsApp Web.

Se o WhatsApp mudar o layout, o ajuste é quase sempre só no dicionário SELETORES.
Cada item tem várias alternativas, testadas na ordem.
"""
import json
import time
from datetime import datetime
from pathlib import Path

from selenium import webdriver
from selenium.common.exceptions import WebDriverException
from selenium.webdriver.common.by import By

from dados import pasta_de_sessao, pasta_do_programa

SELETORES = {
    "logado": ["#pane-side", "#side [contenteditable='true']", "[data-icon='new-chat-outline']"],
    "busca": ["#side [contenteditable='true'][role='textbox']", "#side div[contenteditable='true']", "[data-tab='3']"],
    "campo_mensagem": ["#main footer div[contenteditable='true']", "footer [contenteditable='true'][role='textbox']"],
    "botao_enviar": [  # mensagem só de texto
        "#main footer button[aria-label='Enviar']", "#main footer [role='button'][aria-label='Enviar']",
        "#main footer button[aria-label='Send']", "#main footer [data-icon='send']",
    ],
    "botao_enviar_anexo": [  # tela de prévia: "Enviar 1 item selecionado"
        "[role='button'][aria-label^='Enviar'][aria-label*='selecionad']",
        "button[aria-label^='Enviar'][aria-label*='selecionad']",
        "[aria-label^='Send'][aria-label*='selected']",
        "[data-icon='wds-ic-send-filled']",
    ],
}

# Sem isso o Chrome desacelera a janela quando ela fica minimizada ou coberta por outra.
OPCOES_SEGUNDO_PLANO = [
    "--disable-background-timer-throttling",
    "--disable-backgrounding-occluded-windows",
    "--disable-renderer-backgrounding",
    "--force-device-scale-factor=1",
]

# O anexo é colado (ou arrastado) direto na conversa, como um Ctrl+V. Assim o robô não depende do menu
# de anexo do WhatsApp. O campo abaixo é do próprio robô e serve só para o Chrome ler o arquivo.
_JS_CRIAR_CAMPO = """
document.getElementById('tudu-arquivo')?.remove();
const campo = document.createElement('input');
campo.type = 'file';
campo.id = 'tudu-arquivo';
campo.style.display = 'none';
document.body.appendChild(campo);
return campo;
"""

_JS_ENTREGAR_ARQUIVO = """
const [forma, alvo] = arguments;
const dados = new DataTransfer();
dados.items.add(document.getElementById('tudu-arquivo').files[0]);
if (forma === 'colar') {
  alvo.focus();
  alvo.dispatchEvent(new ClipboardEvent('paste', {clipboardData: dados, bubbles: true, cancelable: true}));
} else {
  const conversa = document.querySelector('#main');
  for (const tipo of ['dragenter', 'dragover', 'drop'])
    conversa.dispatchEvent(new DragEvent(tipo, {dataTransfer: dados, bubbles: true, cancelable: true}));
}
"""

# Aviso do WhatsApp quando recusa o arquivo.
_JS_AVISO_ARQUIVO = """
const texto = document.body.innerText;
const achado = texto.match(/[^\\n]*(não (é |são )?(compatíve(l|is)|suportad[oa]s?)|not supported)[^\\n]*/i);
return achado ? achado[0].slice(0, 200) : null;
"""

# Caixa de legenda: o campo de texto visível que NÃO é o do rodapé da conversa nem o da busca.
_JS_CAMPO_LEGENDA = """
return [...document.querySelectorAll("div[contenteditable='true']")].find(e =>
    e.offsetParent !== null && !e.closest('footer') && !e.closest('#side')) || null;
"""

# Cola o texto como se viesse da área de transferência: preserva quebras de linha e emojis.
_JS_COLAR = """
const [campo, texto] = arguments;
campo.focus();
const dados = new DataTransfer();
dados.setData('text/plain', texto);
campo.dispatchEvent(new ClipboardEvent('paste', {clipboardData: dados, bubbles: true, cancelable: true}));
"""

# Última mensagem enviada por nós: identificação e situação (relógio, tique ou erro).
_JS_ULTIMA_ENVIADA = """
const minhas = [...document.querySelectorAll("#main [data-testid^='conv-msg-']")]
  .filter(m => m.querySelector("[aria-label='Você:'], [aria-label='You:']"));
if (!minhas.length) return null;
const ultima = minhas[minhas.length - 1];
const marcas = [...ultima.querySelectorAll('[data-icon], [aria-label], svg title')]
  .map(e => (e.getAttribute('data-icon') || e.getAttribute('aria-label') || e.textContent || '').trim().toLowerCase());
return {
  id: ultima.getAttribute('data-testid'),
  erro: !!ultima.querySelector("[data-testid='fail-container']") || marcas.includes('ic-error'),
  pendente: marcas.some(m => /schedule|msg-time|^pendente|^pending/.test(m)),
  marcada: marcas.some(m => /(-|^)(dblcheck|check|read)$|ic-done|^(enviada|entregue|lida|reproduzida|sent|delivered|read|played)$/.test(m))
};
"""

# Só a estrutura (sem textos nem nomes) das últimas mensagens, para ajustar a confirmação se preciso.
_JS_ESTRUTURA = """
const ver = (e, n) => {
  if (n > 14) return '';
  const attrs = ['data-icon','data-testid','aria-label','role'].filter(a => e.hasAttribute(a))
    .map(a => a + '=' + e.getAttribute(a).slice(0, 25)).join(' ');
  const titulo = e.tagName.toLowerCase() === 'title' ? ' ' + e.textContent : '';
  return '  '.repeat(n) + e.tagName.toLowerCase() + ' ' + attrs + titulo + '\\n'
    + [...e.children].map(f => ver(f, n + 1)).join('');
};
return [...document.querySelectorAll("#main [data-testid^='conv-msg-']")].slice(-2).map(e => ver(e, 0)).join('---\\n');
"""


# Resultado da busca com o nome do grupo. O WhatsApp acrescenta emojis ao nome ("Tudü | Parceiros 🛠️"), então
# a comparação ignora emojis, maiúsculas e espaços: vale o nome igual ou começando com o que foi digitado.
_JS_ACHAR_GRUPO = """
const limpar = t => (t || '').normalize('NFC').toLowerCase().replace(/[^\\p{L}\\p{N}| ]/gu, '').replace(/\\s+/g, ' ').trim();
const alvo = limpar(arguments[0]);
const titulos = [...document.querySelectorAll("#pane-side span[title]")];
const achado = titulos.find(e => limpar(e.getAttribute('title')) === alvo)
  || titulos.find(e => limpar(e.getAttribute('title')).startsWith(alvo));
if (!achado) return null;
return achado.closest("[role='listitem'],[role='row'],[role='button'],[tabindex]") || achado;
"""

_JS_TITULO_DA_CONVERSA = """
const t = document.querySelector("#main header span[title]");
return t ? t.getAttribute('title') : null;
"""


class NumeroInvalido(Exception):
    pass


class Cancelado(Exception):
    pass


class WhatsApp:
    def __init__(self, avisar, parar):
        self.avisar = avisar  # função que mostra texto na tela
        self.parar = parar    # threading.Event
        self.navegador = None
        self.anexo_info = None

    # ------------------------------------------------------------ sessão

    def aberto(self) -> bool:
        if not self.navegador:
            return False
        try:
            return bool(self.navegador.window_handles)
        except WebDriverException:
            return False

    def abrir(self):
        if not self.aberto():
            self.fechar()
            sessao = pasta_de_sessao()
            sessao.mkdir(parents=True, exist_ok=True)
            opcoes = webdriver.ChromeOptions()
            opcoes.add_argument(f"--user-data-dir={sessao}")
            opcoes.add_argument("--no-first-run")
            opcoes.add_argument("--no-default-browser-check")
            opcoes.add_argument("--start-maximized")
            for opcao in OPCOES_SEGUNDO_PLANO:
                opcoes.add_argument(opcao)
            self.avisar("Abrindo o Chrome...")
            try:
                self.navegador = webdriver.Chrome(options=opcoes)
            except WebDriverException as erro:
                raise RuntimeError(
                    "Não consegui abrir o Chrome. Confira se o Google Chrome está instalado, "
                    "se há internet e se não sobrou outra janela do robô aberta.\n\n"
                    f"{str(erro.msg).splitlines()[0]}")
            self.navegador.get("https://web.whatsapp.com/")
        self.avisar("Esperando o WhatsApp Web. Se aparecer o QR Code, escaneie com o celular.")
        self._esperar(lambda: self._achar("logado"), 240, "O login no WhatsApp Web não foi feito a tempo.")
        self.avisar("WhatsApp conectado.")

    def fechar(self):
        if self.navegador:
            try:
                self.navegador.quit()
            except Exception:
                pass
            self.navegador = None

    # ------------------------------------------------------------ envio

    def enviar(self, numero: str, mensagem: str, video: str = None) -> str:
        """Devolve 'enviado' ou 'não confirmado'. Erros viram exceção."""
        self.navegador.get(f"https://web.whatsapp.com/send?phone={numero}")
        campo = self._esperar(self._campo_ou_invalido, 60, "A conversa não abriu.")
        time.sleep(2)  # deixa o histórico da conversa carregar antes de anotar a última mensagem
        antes = self._ultima_enviada()

        if video:
            self.avisar("Anexando o arquivo...")
            self._anexar(campo, video)
            time.sleep(1)
            campo = self._esperar(lambda: self.navegador.execute_script(_JS_CAMPO_LEGENDA), 20,
                                  "A prévia abriu, mas não achei o campo da legenda.")
            botao = "botao_enviar_anexo"
        else:
            botao = "botao_enviar"

        self._colar(campo, mensagem)
        time.sleep(1)
        enviar = self._esperar(lambda: self._achar(botao), 30, "Não achei o botão de enviar.")
        self._clicar(enviar)
        if video:
            time.sleep(4)
            ainda_aberto = self._achar(botao)
            if ainda_aberto:  # o primeiro clique não pegou
                ainda_aberto.click()
        self.avisar("Conferindo se a mensagem saiu...")
        return self._confirmar(antes)

    def abrir_grupo(self, nome: str, link: str = "") -> str:
        """Abre o grupo (ou o grupo de avisos da comunidade) pelo nome, na busca do WhatsApp. Não envia nada."""
        self.navegador.get("https://web.whatsapp.com/")
        self._esperar(lambda: self._achar("logado"), 60, "O WhatsApp Web não carregou.")
        busca = self._esperar(lambda: self._achar("busca"), 20, "Não achei a caixa de busca do WhatsApp.")
        try:
            busca.click()
        except WebDriverException:  # balão de novidade do WhatsApp por cima da busca
            self.navegador.execute_script("arguments[0].focus();", busca)
        busca.send_keys(nome)
        self.avisar(f'Procurando "{nome}"...')
        resultado = self._esperar(lambda: self.navegador.execute_script(_JS_ACHAR_GRUPO, nome), 20,
                                  f'Não achei "{nome}" na busca. Confira o nome da comunidade e se o número participa dela.')
        time.sleep(1)  # a lista ainda está se atualizando; o clique vale só depois que ela assenta
        resultado = self.navegador.execute_script(_JS_ACHAR_GRUPO, nome) or resultado
        try:
            resultado.click()  # clique de verdade: o clique por script nem sempre abre a conversa
        except WebDriverException:
            self.navegador.execute_script("arguments[0].click();", resultado)
        titulo = self._esperar(lambda: self.navegador.execute_script(_JS_TITULO_DA_CONVERSA), 15,
                               f'Achei "{nome}", mas a conversa não abriu (pode ter aberto só a página da comunidade).')
        return titulo

    def enviar_no_grupo(self, nome: str, link: str, mensagem: str) -> str:
        """Posta a mensagem no grupo. Devolve 'enviado' ou 'não confirmado'; erros viram exceção."""
        self.abrir_grupo(nome, link)
        campo = self._esperar(lambda: self._achar("campo_mensagem"), 30,
                              "O grupo abriu, mas não há campo para escrever. Só administradores podem postar ali?")
        time.sleep(2)
        antes = self._ultima_enviada()
        self._colar(campo, mensagem)
        time.sleep(1)
        botao = self._esperar(lambda: self._achar("botao_enviar"), 30, "Não achei o botão de enviar.")
        self._clicar(botao)
        self.avisar("Conferindo se a mensagem saiu...")
        return self._confirmar(antes)

    def _campo_ou_invalido(self):
        for dialogo in self.navegador.find_elements(By.CSS_SELECTOR, "[role='dialog']"):
            texto = dialogo.text.lower()
            if "inválido" in texto or "invalid" in texto:
                raise NumeroInvalido("Número não tem WhatsApp ou está errado.")
        return self._achar("campo_mensagem")

    def _anexar(self, conversa, caminho):
        self.anexo_info = None
        entrada = self.navegador.execute_script(_JS_CRIAR_CAMPO)
        entrada.send_keys(str(Path(caminho).resolve()))
        self.anexo_info = self.navegador.execute_script(
            "const f = arguments[0].files[0]; return f && (f.type + ' ' + f.size + ' bytes');", entrada)
        for forma in ("colar", "arrastar"):
            self.navegador.execute_script(_JS_ENTREGAR_ARQUIVO, forma, conversa)
            fim = time.time() + (20 if forma == "colar" else 100)
            while time.time() < fim:
                if self.parar.is_set():
                    raise Cancelado()
                if self._achar("botao_enviar_anexo"):
                    return
                aviso = self.navegador.execute_script(_JS_AVISO_ARQUIVO)
                if aviso:
                    raise RuntimeError(f"O WhatsApp recusou o arquivo ({self.anexo_info}): {aviso}")
                time.sleep(0.5)
        raise RuntimeError(f"A prévia do arquivo não abriu ({self.anexo_info}).")

    def _colar(self, campo, mensagem):
        self.navegador.execute_script(_JS_COLAR, campo, mensagem)
        time.sleep(0.5)
        primeira = next((l for l in mensagem.splitlines() if l.strip()), "")[:12]
        if primeira and primeira not in (campo.get_attribute("textContent") or ""):
            raise RuntimeError("Não consegui escrever a mensagem no WhatsApp.")

    def _ultima_enviada(self):
        return self.navegador.execute_script(_JS_ULTIMA_ENVIADA)

    def _confirmar(self, antes) -> str:
        """Espera a mensagem nova sair do relógio. O arquivo pode demorar para subir."""
        id_antes = antes["id"] if antes else None
        inicio = time.time()
        while time.time() - inicio < 600:
            if self.parar.is_set():
                break
            atual = self._ultima_enviada()
            nova = atual and atual["id"] != id_antes
            if nova:
                if atual["erro"]:
                    raise RuntimeError("O WhatsApp marcou a mensagem com erro. Ela não saiu.")
                if atual["marcada"] and not atual["pendente"]:
                    time.sleep(2)
                    return "enviado"
            # Sem relógio depois de 30 s, não há o que esperar: ou não apareceu ou não sei ler o tique.
            if time.time() - inicio > 30 and not (nova and atual["pendente"]):
                break
            time.sleep(1)
        return "não confirmado"

    # ------------------------------------------------------------ apoio

    def _achar(self, chave, visivel=True):
        for seletor in SELETORES[chave]:
            for elemento in self.navegador.find_elements(By.CSS_SELECTOR, seletor):
                try:
                    if not visivel or elemento.is_displayed():
                        return elemento
                except WebDriverException:
                    continue
        return None

    def _clicar(self, elemento):
        # O ícone costuma estar dentro do botão; o clique sobe até ele.
        self.navegador.execute_script(
            "(arguments[0].closest(\"button,[role='button']\") || arguments[0]).click();", elemento)

    def _esperar(self, condicao, segundos, erro):
        fim = time.time() + segundos
        while time.time() < fim:
            if self.parar.is_set():
                raise Cancelado()
            resultado = condicao()
            if resultado:
                return resultado
            time.sleep(0.5)
        raise RuntimeError(erro)

    def salvar_diagnostico(self):
        """Foto da tela e lista de ícones/botões, para ajustar os seletores se o layout mudar."""
        try:
            pasta = pasta_do_programa() / "registros" / "diagnostico"
            pasta.mkdir(parents=True, exist_ok=True)
            marca = datetime.now().strftime("%Y%m%d-%H%M%S")
            self.navegador.save_screenshot(str(pasta / f"{marca}.png"))
            elementos = self.navegador.execute_script("""
                const unicos = (q, a) => [...new Set([...document.querySelectorAll(q)].map(e => e.getAttribute(a)))];
                return {icones: unicos('[data-icon]', 'data-icon'), rotulos: unicos('button[aria-label],[role=button][aria-label]', 'aria-label'),
                        arquivos: unicos('input[type=file]', 'accept')};
            """)
            elementos["campos_de_arquivo"] = self.navegador.execute_script("""
                return [...document.querySelectorAll('input[type=file]')].map(e => ({aceita: e.accept,
                    criado_no_clique: e.hasAttribute('data-tudu'), arquivos: [...e.files].map(f => f.type + ' ' + f.size)}));
            """)
            elementos["aviso"] = self.navegador.execute_script(_JS_AVISO_ARQUIVO)
            elementos["anexo"] = self.anexo_info
            elementos["mensagens"] = self.navegador.execute_script(_JS_ESTRUTURA).splitlines()
            (pasta / f"{marca}.json").write_text(json.dumps(elementos, ensure_ascii=False, indent=2), encoding="utf-8")
            return pasta
        except Exception:
            return None
