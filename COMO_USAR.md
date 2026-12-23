# Disparador Tudü

Envia uma mensagem pelo WhatsApp Web, com vídeo (.mp4) ou imagem (.jpg, .png) opcional.\nSem anexo, use o modelo **Só texto** ou escreva a sua. **Remover anexo** volta para só texto.\nPara imagem, use o modelo **Para imagem** ou escreva a sua: os outros modelos falam em vídeo.

## Planilha

Primeira linha com os títulos, uma pessoa por linha, na primeira aba. Aceita `.xlsx`, `.xls` e `.csv`.

| nome           | telefone         |
|----------------|------------------|
| Maria da Silva | (31) 99999-0000  |

- Pode ter outras colunas (e-mail, CPF etc.), em qualquer ordem: são ignoradas.
- Títulos aceitos para o telefone: os que contêm `telefone`, `celular` ou `whatsapp`, além de `fone` e `número`.
  Se houver duas colunas de telefone, **os dois números recebem**.
- **telefone** é obrigatório: DDD + número, com ou sem +55 e pontuação.
- **nome** é usado no `{nome}` da mensagem (só o primeiro nome). Sem nome, a saudação sai sem ele.
- Faça uma planilha para clientes e outra para prestadores.
- O botão **Baixar planilha modelo** cria o arquivo pronto.

## Teste com um número

1. Abra `dist\TuduDisparador.exe`.
2. Escolha Cliente ou Prestador, a mensagem e o arquivo.
3. Em **Testar antes**, digite o nome e o número e clique em **Enviar teste**.
4. Na primeira vez, escaneie o QR Code (no celular: WhatsApp > Aparelhos conectados).

Confira no celular se chegaram o arquivo e a mensagem como legenda.
O teste não entra no relatório e não bloqueia um envio posterior.

## Envio para a lista

Escolha a planilha e clique em **Enviar para a lista**. O robô:

- pede confirmação com público, mensagem, arquivo e quantidade;
- espera de 10 a 30 segundos entre contatos, variando a cada vez;
- respeita o **Máximo desta vez** (padrão 50);
- pula quem já recebeu o mesmo arquivo (pelo nome) ou, sem anexo, a mesma mensagem;
- para após 3 problemas seguidos.

### Usar o computador durante o envio

Pode usar normalmente: o robô não mexe no mouse, no teclado nem no Ctrl+C. Ele abre uma janela própria
do Chrome, que pode ficar minimizada ou atrás das outras. Use o seu Chrome de sempre para o resto.

- Não feche nem clique dentro da janela do robô, e mantenha o programa Disparador aberto.
- Não deixe o computador suspender ou desligar (bloquear a tela com Win+L costuma funcionar).
- Não abra um segundo Disparador ao mesmo tempo.

O relatório fica em `registros\envios.csv`, ao lado do `.exe`. Status **não confirmado** significa
que é preciso conferir no WhatsApp; o robô não reenvia sozinho.

## Fila do dia (automática)

A tela tem duas abas. **Fila do dia** é a principal: mostra quem chamar e a mensagem de cada um, e tem o
agendamento. **Envio manual** é para mandar uma mensagem sua para uma planilha.

O dashboard monta a fila (tela **Fila de ativação**) e o robô busca sozinho.

**Uma vez só**
1. A API do dashboard precisa da variável `ROBO_ATIVACAO_CHAVE` (texto aleatório com 32 caracteres ou mais)
   e da tabela criada pelo script `scripts/sql/2026-12-ativacao-contatos.sql`.
2. No robô, clique em **Configurar acesso** e preencha o `robo.json`: `endereco` da API, a mesma `chave` e o
   `limite` de envios por dia. Não compartilhe esse arquivo.
3. Faça o login no WhatsApp pelo robô (QR Code) e clique em **Atualizar fila** para conferir.
4. Coloque o horário e clique em **Agendar**.

**Para o envio diário acontecer**, o computador precisa estar ligado, sem suspender, com o usuário do
Windows conectado (a tela pode estar bloqueada) e o Disparador fechado no horário. Em notebook, deixe na tomada.

O que ele faz: envia de segunda a sábado, das 8h às 20h, não chama o mesmo número de novo por 3 dias,
grava o andamento em `registros\fila-AAAA-MM-DD.log` e fecha sozinho. A fila vai sem anexo.

Sem a chave no servidor, dá para usar na mão: baixe a planilha no dashboard e importe em **Escolher planilha**.

### Vídeo tutorial para prestadores aprovados

Quando o administrador aprova os documentos no dashboard, o prestador entra na fila do dia seguinte e recebe o
vídeo uma única vez. O vídeo fica em `midias\\tutorial-prestador.mp4`, ao lado do programa. Para trocar o vídeo,
substitua o arquivo mantendo o mesmo nome.

O cliente novo segue a mesma regra: quem se cadastrou nos últimos 7 dias recebe `midias\\tutorial-cliente.mp4`
uma única vez. Ao levar o programa para outro computador, leve a pasta `midias`.

### Escolher quem recebe

Na aba **Fila do dia**, marque os motivos (ou use **Só clientes** e **Só prestadores**) e, se quiser, desmarque
pessoas na lista. **Enviar selecionados** manda na hora. Ao clicar em **Agendar**, os motivos marcados passam a ser
os do envio automático; pessoas desmarcadas não ficam gravadas. Para mudar os motivos, marque e agende de novo.

### Anexo por motivo (opcional)

Marque os motivos, clique em **📎 Anexar aos motivos marcados** e escolha uma imagem, um vídeo ou um PDF. O arquivo é
copiado para a pasta `midias` e vale no botão de enviar e no envio agendado, até você clicar em **Tirar anexo** (com
os mesmos motivos marcados). Cada pessoa recebe um arquivo só: nos motivos de tutorial, o seu substitui o vídeo.

## Comunidade de prestadores (novos pedidos)

Depois da fila do dia, o envio automático também posta na comunidade do WhatsApp os pedidos novos (publicados nas últimas 24 h e sem prestador). Cada pedido vai **uma vez só**, com o link `use-tudu.com.br/shared/<pedido>` para o prestador se candidatar.

1. Clique em **Comunidade**, escreva o nome **exatamente como aparece no WhatsApp** e clique em **Salvar**.
2. Clique em **Conferir (não envia)**: o robô abre o grupo e diz o nome que achou. Só depois ligue a chave.
3. Ligue **Enviar pedidos novos junto com o envio automático**. **Enviar agora** posta na hora os pedidos que ainda não foram.

O número do robô precisa ser administrador da comunidade. O servidor só libera o envio com `COMUNIDADE_ATIVA=true`; na homologação fica desligado para nenhum pedido de teste chegar ao grupo de verdade.

## Cliques nos links

Com `LINK_RASTREIO_BASE` configurado no servidor, o link das mensagens passa pela API e o painel mostra quem clicou, por motivo, e quem ativou depois (cliente criou pedido, prestador mandou proposta). A prévia que o próprio WhatsApp gera não conta como clique. O robô mantém o link `.../r/...` na mensagem (use `LINK_RASTREIO_BASE=https://link.use-tudu.com.br`, que o app não captura) (é o que conta o clique), e o clique já abre a tela do assunto, como o chat do pedido.

## Levar para outro computador

1. Copie só o `dist\TuduDisparador.exe` (pendrive ou Google Drive) para uma pasta própria, por exemplo
   `C:\TuduDisparador`.
2. O outro computador precisa de Windows 10 ou 11, Google Chrome e internet. Não precisa de Python.
3. Na primeira vez, o Windows pode mostrar "O Windows protegeu o computador", porque o programa não tem
   assinatura digital: **Mais informações > Executar assim mesmo**. Antivírus também pode reclamar.
4. Para conferir o computador sem enviar nada, rode `TuduDisparador.exe --autoteste` e abra
   `registros\autoteste.txt`.
5. Leia o QR Code lá. O login não vai junto com o arquivo.

Se quiser que o outro computador não repita quem já recebeu, copie também a pasta `registros`.

## Novos modelos e públicos

Na primeira execução é criado o `modelos.json` ao lado do `.exe`. Edite no Bloco de Notas: para um novo
modelo, adicione em `modelos`; para um novo cenário, adicione um item em `publicos` (`id`, `nome`,
`cor`, `modelos`). Use `\n` para quebrar linha. Apagar o arquivo volta aos modelos originais.

## Se parar de funcionar

O WhatsApp muda o layout de vez em quando. O robô salva uma foto da tela em `registros\diagnostico`;
com esses arquivos dá para ajustar os `SELETORES` em `whatsapp.py` e gerar o executável de novo:

```powershell
.\gerar_executavel.ps1
```

As fotos podem mostrar conversas e contatos, então compartilhe com cuidado.

## Cuidado com bloqueio

O WhatsApp pode banir números que fazem disparo automatizado. Envie só para quem tem cadastro na Tudü,
comece com poucos por dia e tire da planilha quem pedir para não receber mais.

## Lotes por prioridade, vários horários e teto por dia

Para o número parecer um atendimento humano, o envio automático manda lotes pequenos ao longo do dia:

- Cada horário do agendamento tem um **nível** e um **máximo de mensagens**. Use **+ Horário** para adicionar e ✕ para tirar. **Usar sugestão** preenche uma agenda pronta; clique em **Agendar** para valer.
  - **Urgentes** (conversa ou pedido parado): fechado e falta pagar, enviou valor ou horário, profissional perguntou ou respondeu, prestador não respondeu, pedido sem proposta.
  - **Normais**: vídeos de tutorial, documento recusado e documento não enviado.
  - **Baixa prioridade**: prestador sem proposta, cliente sem pedido e já contratou.
- **Comunidade a cada 10 minutos:** em **Comunidade**, clique em **Ligar a cada 10 min**. Só aparece na tela quando há pedido novo recém-criado (últimos 20 minutos) e com vaga, até 3 por vez. Pedido antigo não vai ao grupo. A comunidade funciona até as 22h (as mensagens individuais, até as 20h).
- A agenda sugerida usa **Todos os motivos** em todos os horários: cada lote busca a fila do momento, então o que for chegando entra no lote seguinte.
- **Pedido sem proposta** chama os prestadores (5 por vez, a cada 4 horas, no máximo 3 vezes por pedido), não o cliente.
- Alguns avisos terminam com "é só responder SAIR". Quem responder, exclua no painel, em **Fila de ativação**, "Quem não quer receber mensagens".
- Dentro de cada lote os urgentes saem primeiro. Quem já recebeu aviso recentemente não recebe de novo.
- **Máximo por dia neste número** (padrão 60): soma o envio automático e o manual. Ao atingir, o automático para e avisa. No envio manual o programa pergunta antes de passar do máximo.
- O robô para sozinho se, depois de 6 envios, metade deu problema (possível bloqueio do número).
- Sem agenda por nível, o envio automático funciona como antes: um horário, todos os motivos marcados, até o "Máximo desta vez".

## Trava contra repetição

Quem já recebeu uma mensagem não recebe outra no mesmo dia. Depois disso, vale o intervalo do próximo motivo: 3 dias no geral, 7 para documentos, prestador sem proposta e cliente sem pedido, 30 para quem já contratou. Os tutoriais liberam no dia seguinte.

- Na lista, a pessoa travada aparece com cadeado e o prazo, e não pode ser marcada.
- Motivo sem ninguém liberado fica desabilitado, com o prazo para voltar. A escolha feita antes volta sozinha quando libera.
- "Cliente sem pedido (1 · 1 🔒)" quer dizer 1 liberado e 1 aguardando.
- O envio automático segue a mesma regra. No modo de teste não há trava.
- A trava usa o histórico deste computador (pasta "registros"). Não apague essa pasta; ao trocar de computador, leve junto. O dashboard também tira da fila quem já foi chamado.

A coluna **Pedido** mostra o número do pedido que motivou o aviso, para comparar no dashboard. Motivos sem pedido (cadastro, documentos) ficam em branco.

## Feriados

Em feriado nacional ou de São Paulo (incluindo a Sexta-feira Santa) nada é enviado, nem pela fila nem pelo grupo, mesmo no botão de envio. Carnaval e Corpus Christi são dias normais.
