# Acesso Remoto (rede doméstica)

Programa de acesso remoto, no estilo AnyDesk, para uso dentro de uma rede
doméstica (LAN). É um **único aplicativo** (`app.py`) que faz os dois
papéis ao mesmo tempo:

- Ao abrir, já fica pronto para **ser acessado**: mostra seu IP na rede
  local e uma senha gerada automaticamente (renovável a qualquer momento
  com um clique).
- Também tem um campo para você **acessar outro computador**: basta
  informar o IP e a senha exibidos na tela da outra máquina (que também
  precisa estar com o app aberto).

Por baixo dos panos, a comunicação usa duas conexões TCP simples: uma
para o vídeo (frames JPEG da tela) e outra para os comandos de controle
(mouse/teclado, em JSON). As duas são criptografadas (TLS) e o acesso é
protegido por senha e por uma autorização na tela de quem vai ser acessado.

## Instalação (a partir do código-fonte)

Em **ambas** as máquinas:

```bash
python -m venv venv
source venv/bin/activate  # Windows: venv\Scripts\activate
pip install -r requirements.txt
```

No Linux, o `pynput` precisa de um servidor X11 (não funciona em Wayland
puro) para controlar mouse/teclado.

## Uso

Nas duas máquinas:

```bash
python app.py
```

Na janela que abrir:

- Em **"Permitir que me acessem"**, veja seu IP e a senha gerada — passe
  essas informações (por WhatsApp, por exemplo) para quem for te acessar.
- Em **"Acessar outro computador"**, digite (ou escolha na lista de IPs
  já usados) o IP e a senha mostrados na tela da outra máquina, e clique
  em **Conectar**. Uma nova janela abre com a tela remota; mova o mouse,
  clique e digite dentro dela para controlar a outra máquina.
- Na máquina acessada aparece um **pedido de autorização** com o IP de
  quem está tentando entrar. Sem resposta em 30 segundos, o acesso é
  recusado. Para acessar um computador sem ninguém na frente dele,
  desmarque antes **"Pedir minha autorização a cada acesso"** nele; a
  opção volta marcada toda vez que o programa abre.
- Durante um acesso, a máquina acessada mostra um aviso em vermelho e o
  botão **"Desconectar"**.
- **Copiar e colar texto** funciona nos dois sentidos durante o acesso:
  copie num computador e cole no outro (até 500 KB; imagens e arquivos
  não). O que já estava copiado na máquina acessada antes do acesso não é
  enviado, mas o último texto copiado na máquina que acessa vai para a
  outra ao abrir a janela remota: cuidado com senhas. Para desligar,
  desmarque a opção no app, em qualquer um dos dois lados.
- As duas máquinas precisam estar na **mesma versão** do programa.
- Todo IP que você conseguir conectar fica salvo num histórico local (no
  seu usuário do Windows, não é compartilhado com ninguém), disponível
  no campo de IP na próxima vez. Use **"Limpar histórico"** para apagar
  essa lista.

## Versão instalável (Windows, .exe)

Não é necessário ter Python instalado nas máquinas Windows para usar o
programa. A cada push no branch `main`, o GitHub Actions gera
automaticamente `AcessoRemoto.exe` e publica numa Release do GitHub.

**Link fixo de download** (sempre aponta para a versão mais recente):

```
https://github.com/zaureliojr-bit/acessoRemoto/releases/latest/download/AcessoRemoto.exe
```

Salve esse link nos favoritos — ele nunca muda, então não é preciso
caçar o build mais recente na aba Actions a cada atualização.

Basta dar duplo clique no `AcessoRemoto.exe` em cada máquina — a
interface é a mesma descrita na seção "Uso" acima. O próprio app tem um
botão **"Verificar atualizações"** no rodapé, que avisa quando sai uma
versão nova e oferece abrir a página de download.

O Windows Defender/SmartScreen pode alertar por ser um executável não
assinado digitalmente — isso é esperado para um projeto pessoal sem
certificado de assinatura de código; escolha "Executar assim mesmo". O
Firewall do Windows também pode pedir permissão de rede na primeira
execução — permita o acesso para redes privadas/domésticas.

### Gerar o .exe manualmente (opcional)

Em uma máquina Windows com Python instalado:

```
pip install -r requirements.txt
pip install pyinstaller
pyinstaller --onefile --noconsole --name AcessoRemoto app.py
```

O `.exe` fica em `dist/`.

### Uso avançado via linha de comando (opcional)

Os scripts `server.py` e `client.py` continuam disponíveis separadamente
para quem preferir rodar cada papel manualmente (ex.: servidor sem
interface gráfica numa máquina "headless") ou definir uma senha fixa em
vez da gerada automaticamente:

```bash
python server.py --password "escolha-uma-senha-forte"
python client.py 192.168.0.42 --password "escolha-uma-senha-forte"
```

Opções úteis do `server.py`: `--monitor N` (monitor a capturar),
`--quality N` (qualidade JPEG 1-100), `--fps N`, `--video-port` /
`--control-port`.

## Avisos de segurança

- **Feito para uso em rede local.** Não exponha as portas 5000/5001 à
  internet (não faça port-forward no roteador).
- Vídeo e controle são criptografados com TLS. O certificado é gerado na
  hora por cada computador; quem garante que não há um intermediário é a
  senha, que entra no cálculo da prova trocada entre os dois lados (a
  senha em si nunca é enviada).
- Errar a senha 5 vezes bloqueia aquele IP por 1 minuto.
- A senha muda a cada abertura do programa ou ao clicar em "Gerar nova
  senha", o que também encerra o acesso em andamento.
- O `server.py` não sincroniza a área de transferência e não pede autorização: quem tiver a senha entra. Use uma
  senha longa.
- Este código não passou por uma revisão de segurança independente. Evite
  usá-lo em computadores com dados sensíveis de terceiros.

## Alt+Tab, Alt+F4 e tecla Windows

Enquanto a janela de visualização remota estiver em primeiro plano (na
máquina que está controlando), as combinações com o Alt esquerdo (Alt+Tab, Alt+F4), a tecla Windows e
o Print Screen são capturados
antes de chegar ao Windows local e reenviadas para a máquina remota —
assim quem está sendo controlado é a máquina remota, não a sua. Esse
recurso só existe no Windows (é uma limitação do próprio sistema
operacional local interceptar essas teclas antes de qualquer aplicativo
comum recebê-las).

## Limitações conhecidas / próximos passos

- Um acesso por vez em cada computador.
- Sem transferência de arquivos (pode ser adicionada depois).
- No Linux/Wayland, controle remoto de mouse/teclado não funciona
  (limitação do `pynput`); funciona normalmente em X11 e Windows.

## Testes

```bash
python -m unittest discover -s tests
```

A cada push fora do `main`, o workflow **Testes** roda os testes no
Windows e gera um `AcessoRemoto.exe` de teste, disponível nos artefatos da
execução (aba Actions).
