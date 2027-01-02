# tarefas

Lista usada pela skill `caca-bugs` (`.claude/skills/caca-bugs`). Conferir com:
`python .claude/skills/caca-bugs/scripts/tarefas.py confere tarefas.md --codigo .`

## 1. Corrigir o teclado
> Corrigir o teclado

- [x] Atalhos como Ctrl+C e Ctrl+V chegam completos ao outro computador
  - onde: teclado.py :: if len(name) == 1:
  - caminho: Conectar > janela remota > Ctrl+C
  - prova: tests/test_teclado.py (Linux e Windows) e teste com teclado simulado no Linux
- [x] F1 a F12, Insert e Enter do teclado numérico são enviados
  - onde: teclado.py :: *(f"f{n}" for n in range(1, 13))
  - caminho: Conectar > janela remota > F5
  - prova: tests/test_teclado.py, test_teclas
- [x] Toda tecla pressionada é solta, também ao perder o foco ou cair a conexão
  - onde: teclado.py :: def release_all(self)
  - caminho: segurar Ctrl e trocar de janela
  - prova: test_perda_de_foco_solta_tudo_uma_vez e test_queda_solta_teclas_e_libera_nova_sessao
- [x] Alt+Tab e tecla Windows vão para o remoto e voltam ao PC local ao sair
  - onde: visualizador.py :: def redirect(cls
  - caminho: janela remota > Alt+Tab
  - prova: tests/test_janela.py, teclas reais no Windows do GitHub; test_tecla_windows_solta_ao_perder_foco e test_sem_janela_ativa_nao_captura
- [x] AltGr (`/` e `?` em alguns teclados) funciona no outro computador
  - onde: teclado.py :: def _altgr_held(self)
  - caminho: janela remota > AltGr+Q no teclado ABNT2
  - prova: tests/test_janela.py, teclas reais no Windows do GitHub, test_altgr_no_teclado_abnt2
- [x] Alt+F4 fecha o programa remoto, e não a janela local
  - onde: visualizador.py :: _VK_LALT: "alt"
  - caminho: janela remota > Alt+F4
  - prova: tests/test_janela.py, teclas reais no Windows do GitHub
- [x] Print Screen, Menu, Pause e Num Lock são enviados
  - onde: host.py :: "print_screen": Key.print_screen
  - caminho: janela remota > Print Screen
  - prova: tests/test_janela.py, teclas reais no Windows do GitHub (Print Screen); test_teclas (Menu, Pause e Num Lock, só a tradução)
- [ ] Conferido entre dois computadores Windows reais, com acentos e Ç

## 2. Fazer as melhorias
> Fechei o pull request, vamos fazendo as melhorias depois eu testo

- [x] Tela, mouse e teclado passam criptografados
  - onde: seguranca.py :: def create_server_context():
  - caminho: automático ao conectar
  - prova: test_video_e_controle, test_intermediario_nao_consegue_repassar e test_falso_servidor_nao_e_aceito
- [x] Cada acesso pede autorização, com recusa automática em 30 segundos
  - onde: app.py :: class PermissionDialog(tk.Toplevel):
  - caminho: outro computador clica em Conectar > janela "Pedido de acesso"
  - prova: test_recusado_pela_pessoa e teste da interface no Linux (permitir e recusar)
- [x] Cinco senhas erradas bloqueiam o IP por 1 minuto
  - onde: seguranca.py :: class AttemptLimiter:
  - caminho: errar a senha cinco vezes
  - prova: test_bloqueio_por_tentativas e test_bloqueio_expira
- [x] Trocar a senha ou clicar em Desconectar encerra o acesso
  - onde: host.py :: def disconnect(self)
  - caminho: tela principal > Gerar nova senha ou Desconectar
  - prova: test_trocar_senha_derruba_acesso e test_desconectar
- [x] A queda de conexão é avisada, com opção de reconectar
  - onde: app.py :: def _connection_lost(self
  - caminho: fechar o programa no computador acessado
  - prova: teste da interface no Linux, com Desconectar
- [x] Clique do meio, monitor deslocado e comando inválido
  - onde: host.py :: self.origin[0]
  - caminho: clicar com o botão do meio na janela remota
  - prova: test_origem_do_monitor, test_evento_invalido_nao_derruba_controle e teste da interface no Linux
- [x] Bloqueio de tela ou aviso do Windows por mais de 15 segundos não derruba o acesso
  - onde: host.py :: FRAME_KEEPALIVE, b""
  - caminho: bloquear a tela do computador acessado
  - prova: test_captura_recusada_mantem_conexao (falha de captura simulada)
- [x] Versão antiga no outro computador gera aviso claro para atualizar
  - onde: visualizador.py :: VERSION_MESSAGE
  - caminho: conectar num computador com a versão antiga
  - prova: test_versao_antiga_tem_aviso_claro e 20 tentativas contra a versão publicada
- [x] O .exe de teste não oferece uma versão mais antiga como se fosse nova
  - onde: app.py :: def is_test_build(
  - caminho: Verificar atualizações
  - prova: test_versao_de_teste_nao_oferece_download
- [x] Quem cancela o pedido de acesso pode tentar de novo sem esperar
  - onde: host.py :: def _ask(self
  - caminho: fechar o programa enquanto espera a autorização
  - prova: test_desistir_do_pedido_libera_o_computador
- [x] Rolagem do mouse funciona quando quem controla usa Linux
  - onde: visualizador.py :: "<Button-4>"
  - caminho: janela remota > rolar
  - prova: tests/test_janela.py, test_rolagem (Linux e Windows)
- [x] O IP aparece certo em rede sem internet
  - onde: app.py :: def local_ip():
  - caminho: abrir o programa sem internet
  - prova: test_rede_sem_internet (rede simulada)
- [x] Conexões sem senha têm limite de quantidade
  - onde: host.py :: class PendingConnections:
  - caminho: automático
  - prova: test_limite_de_conexoes_sem_senha e test_conexao_parada_expira
- [ ] Transferir arquivos
- [ ] Escolher o monitor no aplicativo
- [ ] Assinatura digital do .exe
- [ ] Decidir se a identidade DrogaLink Remote será usada
- [ ] Publicado no main (o link de download ainda tem só a correção do teclado)

## 3. Copiar e colar entre PCs
> Copiar e colar entre PCs

- [x] Texto copiado em um computador cola no outro, nos dois sentidos
  - onde: area_transferencia.py :: class ClipboardSync:
  - caminho: copiar > clicar na janela remota > Ctrl+V
  - prova: test_area_de_transferencia e teste no Linux com duas telas separadas
- [x] O que já estava copiado no computador acessado não é enviado
  - onde: app.py :: self.clipboard.skip_current()
  - caminho: copiar antes de autorizar o acesso
  - prova: test_conteudo_anterior_nao_e_enviado e teste com duas telas
- [x] Dá para desligar em qualquer um dos lados
  - onde: app.py :: self.share_clipboard_var = tk.BooleanVar(value=True)
  - caminho: tela principal > caixa "Copiar e colar texto entre os computadores"
  - prova: teste com duas telas no Linux, desligando no computador acessado
- [ ] Conferido entre dois computadores Windows reais

## 4. Adicionar o caça-bugs e fazer a varredura
> Adicione o caça bug nesse repositorio e faça uma varredura de tudo que foi feito e do que falta ser feito

- [x] A skill está no repositório
  - onde: .claude/skills/caca-bugs/SKILL.md :: name: caca-bugs
  - caminho: pedir "revise com o caça-bugs" numa sessão deste repositório
  - prova: varre.py e tarefas.py rodaram a partir da pasta instalada
- [x] Varredura do que foi feito e do que falta
  - onde: tarefas.md :: ## 2. Fazer as melhorias
  - caminho: abrir este arquivo
  - prova: 24 testes passando e defeitos reproduzidos em teste, listados acima como abertos
