import time
import pandas as pd
from selenium import webdriver
from selenium.webdriver.common.keys import Keys
from selenium.webdriver.common.by import By  # Importando o By
import keyboard
import tkinter as tk
from tkinter import filedialog, messagebox
from selenium.webdriver.support.ui import WebDriverWait
from selenium.webdriver.support import expected_conditions as EC

# Função para formatar e validar os números de telefone
def formatar_telefone(telefone):
    # Remover caracteres especiais
    telefone = telefone.replace("(", "").replace(")", "").replace(" ", "").replace("-", "")
    # Verificar se o número tem 10 ou 11 dígitos e adicionar o código do Brasil
    if len(telefone) == 10:  # (xx) xxxx-xxxx
        return f"+55{telefone[:2]}{telefone[2:]}"
    elif len(telefone) == 11:  # (xx) xxxxx-xxxx
        return f"+55{telefone[:2]}{telefone[2:]}"
    else:
        return None  # Caso o número não tenha 10 ou 11 dígitos

# Função para enviar a mensagem no WhatsApp usando o link
def enviar_mensagem(navegador, telefone, mensagem):
    try:
        # Construir a URL do WhatsApp
        url = f"https://web.whatsapp.com/send?phone={telefone}&text={mensagem}"
        
        # Abrir a URL do WhatsApp no navegador
        navegador.get(url)
        
        # Aguardar o carregamento da página
        time.sleep(5)
        
        # Esperar até o elemento estar presente
        campo_texto = WebDriverWait(navegador, 10).until(
            EC.presence_of_element_located((By.XPATH, '//*[@id="main"]/footer/div[1]/div/span/div/div[2]/div[1]/div[2]/div/p/span'))
        )

        # Agora você pode enviar a mensagem
        campo_texto.send_keys(Keys.ENTER)       
        time.sleep(10)

        print(f"Mensagem enviada para {telefone}")
    except Exception as e:
        print(f"Erro ao enviar mensagem para {telefone}: {e}")

# Função para processar o arquivo e enviar as mensagens
def processar_arquivo(caminho_arquivo, navegador, root):
    try:
        # Carregar a planilha Excel
        contatos_df = pd.read_excel(caminho_arquivo)
    except Exception as e:
        messagebox.showerror("Erro", f"Erro ao carregar o arquivo: {e}")
        return

    # Mensagem a ser enviada
    mensagem = "Olá, você tem um precatório contra a fundação casa e não sabe quando vai receber? A Willians Invest tem a solução para você! Clique no link que iremos calcular uma proposta de pagamento à vista para você!"

    # Iterar pelos contatos na planilha
    for i, row in contatos_df.iterrows():
        telefone1 = row.get('TELEFONE 1')
        telefone2 = row.get('TELEFONE 2')

        # Verificar e enviar para telefone1
        if pd.notna(telefone1):
            numero_formatado1 = formatar_telefone(telefone1)
            if numero_formatado1:
                enviar_mensagem(navegador, numero_formatado1, mensagem)

        # Verificar e enviar para telefone2
        if pd.notna(telefone2):
            numero_formatado2 = formatar_telefone(telefone2)
            if numero_formatado2:
                enviar_mensagem(navegador, numero_formatado2, mensagem)

        # Esperar um tempo para não enviar todas as mensagens de forma muito rápida
        time.sleep(3)

    # Fechar a interface gráfica automaticamente após o processamento
    print("Processamento concluído.")
    root.quit()  # Fecha a interface gráfica

# Função para criar a interface gráfica
def criar_interface(navegador):
    while len(navegador.find_elements(By.CLASS_NAME, "x1qlqyl8.x1pd3egz.xcgk4ki")) < 1:
        time.sleep(1)  # Esperar 1 segundo antes de tentar novamente
        
    root = tk.Tk()
    root.title("Enviar Mensagens pelo WhatsApp")
    root.geometry("400x200")

    # Instruções
    label = tk.Label(root, text="Selecione a planilha:", padx=10, pady=10)
    label.pack(padx=20, pady=20)

    # Função para abrir o diálogo e processar o arquivo selecionado
    def selecionar_arquivo():
        caminho_arquivo = filedialog.askopenfilename(title="Selecione o arquivo Excel", filetypes=[("Arquivos Excel", "*.xls *.xlsx")])
        
        if caminho_arquivo:
            # Processar o arquivo Excel selecionado
            processar_arquivo(caminho_arquivo, navegador, root)

    # Botão para selecionar a planilha e iniciar o processo
    botao_selecionar = tk.Button(root, text="Selecionar Planilha", command=selecionar_arquivo)
    botao_selecionar.pack(pady=10)

    # Rodar a interface gráfica
    root.mainloop()

# Função para iniciar o WhatsApp Web e aguardar a autenticação
def iniciar_whatsapp():
    # Abrir o WhatsApp Web
    navegador = webdriver.Chrome()
    navegador.get("https://web.whatsapp.com/")
    print("Escaneie o QR Code para autenticação")
    
    # Esperar o QR code ser escaneado e o WhatsApp Web ser carregado
    time.sleep(15)  # Ajuste esse tempo conforme necessário para o login

    # Após a autenticação, iniciar a interface para selecionar a planilha
    criar_interface(navegador)

# Iniciar o processo
iniciar_whatsapp()
