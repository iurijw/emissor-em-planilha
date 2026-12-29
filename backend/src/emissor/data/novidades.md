# Novidades do Emissor em Planilha

<!--
Mostradas no app (ícone de atualizações no topo) e copiadas para a release pelo workflow "Publicar versão",
que recusa publicar uma versão sem seção aqui. Uma seção por versão, a mais nova em cima, no formato
"## X.Y.Z (DD/MM/AAAA)" seguido de itens "- ". Escreva para quem usa o sistema: o que mudou na tela ou na nota,
sem nomes de código, PR ou leiaute.
-->

## 0.33.0 (29/12/2026)

- Prévia da nota: veja o PDF da nota avulsa antes de emitir e uma nota de exemplo ao cadastrar a tributação.
- Aluguel: as notas de locação de imóveis e de equipamentos saem sempre no formato novo da Sefin, mesmo em quem também emite notas de serviço no sistema.
- Segurança: componentes do sistema atualizados.

## 0.32.0 (23/12/2026)

- Aluguel de equipamentos: notas de locação de bens móveis pela planilha e pela nota avulsa, com busca do código NCM.
- Bens: página nova para cadastrar os imóveis e equipamentos que você aluga. Na planilha, basta o nome do bem.
- Aluguel de imóveis: brasileiros e estrangeiros na mesma aba, sem repetir o valor quando a moeda é o Real.
- Tabela: na linha de cliente do exterior, as células obrigatórias que faltam aparecem marcadas.

## 0.31.0 (18/12/2026)

- Tributações: a tributação normal, com ISS, também serve para tomador no exterior. Marque "O tomador fica no exterior?" e preencha o comércio exterior; na tabela aparecem as colunas do exterior.
- Comércio exterior: o Real entrou na lista de moedas, para cliente do exterior que paga em reais.
- Emissão: pronta para a nova versão da NFS-e; quando a Sefin exigir, as notas vão pelo endereço novo dela.

## 0.30.0 (18/12/2026)

- Tabela: notas para clientes do exterior também pela planilha. Na aba com tributação de exportação aparecem as colunas País, NIF, endereço no exterior e valor na moeda estrangeira; o CNPJ/CPF fica vazio.

## 0.29.0 (16/12/2026)

- Tabela: colar uma linha copiada com várias linhas selecionadas preenche todas elas, como no Excel.
- Integrações: os webhooks e a API dizem de onde veio a nota (aba da tabela, nota avulsa, API ou cobrança).

## 0.28.0 (12/12/2026)

- Tabela: barra de botões nova, com ícones; "Exportar" virou um menu com Excel, CSV e modelo em branco.
- Tabela: as colunas Competência e Informações adicionais também podem ser arrastadas para outra posição.
- Login: gerenciadores de senhas (Enpass, Bitwarden, 1Password e outros) passam a reconhecer e preencher os campos.
- Emissão: quando a Sefin não consegue conferir o certificado na hora (E0715), a mesma nota é enviada de novo sozinha.

## 0.27.1 (10/12/2026)

- Tributações: o sistema avisa antes de emitir quando a prefeitura não tem o código de tributação municipal informado, em vez de a nota ser recusada.

## 0.27.0 (10/12/2026)

- Tabela: novas colunas "Competência" e "Informações adicionais", escondidas por padrão e ligadas no botão "Colunas". Competência em branco continua sendo o dia da emissão.
- Importar planilha: as colunas "Competência" e "Informações adicionais" são lidas e aparecem sozinhas na tabela.
- Nota avulsa: campo "Competência" para emitir com outra data de competência.
- Instalação pelo iniciar.bat: se a atualização da página falhar, o sistema tenta de novo e abre com a página anterior em vez de ficar parado.

## 0.26.0 (08/12/2026)

- Emissão: o sistema já aceita a versão 1.02 do novo leiaute da nota; se a Sefin passar a exigi-la, a nota é enviada de novo nela sozinha, sem nada a fazer.
- Homologação: quando a Produção Restrita não reconhece a inscrição municipal da empresa, a nota é enviada de novo sem ela, sem mexer nas configurações.
- Clientes: a lista mostra 50 clientes por página, mais rápida com cadastros grandes.

## 0.25.0 (07/12/2026)

- Emissões: "Importar notas" traz para o sistema as notas que a empresa já emitiu pelo portal ou por outro programa, buscadas no Ambiente Nacional, com XML e PDF, e cadastra os clientes delas (opção ligada por padrão). Disponível na instalação própria.
- Emissões: a lista segue a data de emissão das notas.

## 0.24.1 (04/12/2026)

- Emissões: "Filtros avançados" para procurar notas por CNPJ/CPF, nome, número, chave, valor, descrição, tributação e número da DPS e, para quem acessa mais de uma empresa, pesquisar nas notas de várias empresas ao mesmo tempo.
- Segurança: as planilhas exportadas gravam todo texto como texto, inclusive o nome da tributação e da empresa, para que nada vire fórmula ao abrir no Excel.

## 0.24.0 (03/12/2026)

- Configuração inicial e Configurações → Tributações: as tributações e os clientes podem vir das notas que você já emitiu, buscadas no Ambiente Nacional, sem precisar juntar os XMLs.
- Tabela: a célula do valor aceita contas, como no Excel (`=300+23+52`), e a conta volta quando você abre a célula de novo.
- Tabela: as colunas podem ser alargadas ou estreitadas arrastando a borda do título.
- Tabela: depois de digitar numa célula, o Enter leva para a célula da direita.

## 0.23.1 (30/11/2026)

- Virada do leiaute da NFS-e em produção (01/12): se a Sefin recusar a nota pelo leiaute, o sistema reenvia a mesma nota no leiaute que ela aceita, sem você precisar fazer nada.

## 0.23.0 (30/11/2026)

- Nota avulsa: dá para emitir sem tomador ("Onde está o tomador?" → Não informado).
- Tabela: linha sem CNPJ/CPF e sem nome sai sem tomador, com aviso para confirmar antes de emitir.
- Certificado recusado pela Sefin ou pelo Ambiente Nacional agora aparece com essa mensagem, em vez de "a conexão caiu".

## 0.22.0 (29/11/2026)

- Emissão: quando a Sefin muda o leiaute sem aviso, o sistema reenvia a nota no formato certo sozinho.
- Emissão: a conferência de uma nota cuja resposta se perdeu voltou a funcionar na homologação.
- Suporte: a conversa abre nas últimas mensagens, separa os dias e envia com Enter.
- Fim do teste grátis: o cadastro do cartão é feito direto na página de pagamento.
- Instalação no seu computador: dá para começar como procurador da empresa já na configuração inicial.

## 0.21.1 (26/11/2026)

- Depois de uma atualização, uma aba que ficou aberta recarrega sozinha ao abrir a tabela, em vez de mostrar um erro.

## 0.21.0 (26/11/2026)

- Avisos: um sino no topo mostra as novidades e os avisos importantes da hospedagem.
- Suporte: um ícone de conversa no topo abre um chat direto com o suporte. A resposta fica guardada e aparece na próxima vez que você abrir o sistema.

## 0.20.3 (26/11/2026)

- Homologação: as notas de teste voltam ao leiaute que a Produção Restrita aceita (a Sefin recusava as da 0.20.2).
- Integrações: a documentação da API ganhou exemplos e a explicação de cada campo.

## 0.20.2 (26/11/2026)

- Homologação: as notas seguem o leiaute novo da Produção Restrita, publicado em 25/11/2026 (sem ele a Sefin recusava as notas de teste).

## 0.20.1 (25/11/2026)

- Emissões: o Excel pode sair só com as notas marcadas ("Excel das selecionadas").
- O aviso de serviço que a prefeitura não tem cadastrado não aparece mais por engano quando a prefeitura usa código municipal (por exemplo 06.04.01.604).

## 0.20.0 (25/11/2026)

- Notas de aluguel de imóveis (obrigatórias a partir de 01/12): na aba com a tributação de locação, a tabela ganha as colunas do imóvel (endereço, IPTU, condomínio, vencimento...), também na importação e na nota avulsa.
- A configuração inicial traz o imóvel das notas de aluguel já emitidas.
- Emissões: uma nota com erro pode ser excluída depois que "Verificar na Sefin" confirma que ela não existe.

## 0.19.2 (24/11/2026)

- Logo nova: três folhas em lote com a grade da planilha.
- Janela estreita: o topo não passa mais da tela. Os nomes das seções viram ícones (o nome aparece ao passar o mouse) e, no celular, a empresa fica ao lado da logo.

## 0.19.1 (18/11/2026)

- Tributações: digitar um percentual de retenção não tira mais o cursor do campo quando aparece a opção de arredondar para cima, e o exemplo que aparecia ao marcá-la saiu.

## 0.19.0 (17/11/2026)

- Retenções: escolha se "Contribuições Sociais - Retidas" soma PIS, COFINS e CSLL ou leva o percentual que o tomador reteve de fato, e se os centavos de cada imposto arredondam sempre para cima.
- Tabela: troque a tributação da aba pela barra de cima e arraste as colunas para mudar a ordem.
- Nota avulsa: copie uma nota já emitida e reaproveite descrições e tributações usadas antes.
- Tributações: renomeie a padrão e copie qualquer uma para criar outra.
- Emissões: exclua da lista as notas que não chegaram a ser emitidas.
- Importar planilha mostra um exemplo do formato aceito e um modelo para baixar.
- O aviso para ativar a verificação em duas etapas pode ser dispensado de vez.

## 0.18.0 (16/11/2026)

- Modo escuro: segue o tema do computador, ou escolha Claro ou Escuro em Minha conta → Aparência.
- Para quem instala por conta própria: as configurações do servidor ficam explicadas no arquivo `.env.example`.

## 0.17.1 (16/11/2026)

- Corrigido: o cancelamento de notas emitidas por procuração era recusado pela Sefin (E0813).
- Retenções: a nota soma CSLL, PIS e COFINS retidos em "Contribuições Sociais - Retidas", e o valor líquido sai igual ao da Sefin. O campo da tributação pede só a CSLL.

## 0.17.0 (16/11/2026)

- Integrações: API com tokens e webhooks para ligar o emissor a outros sistemas (Configurações → Integrações).
- Notas automáticas dos pagamentos do Asaas e da Stripe: a nota sai sozinha quando a cobrança é paga.
- Importar na tabela o relatório de comissões da Shopee, uma linha por loja.
- Corrigido: uma nota avulsa na fila impedia emitir a próxima.

## 0.16.0 (15/11/2026)

- Avisos do que a prefeitura cadastrou no Sistema Nacional para o serviço: retenção do ISS, regime especial, mudança de alíquota e benefício municipal.
- Os avisos aparecem na tela de tributação e antes de emitir, só para conferir; nunca impedem a emissão.

## 0.15.0 (15/11/2026)

- Janelas e menus mais fáceis de usar pelo teclado: Esc e clicar fora fecham, e o foco volta para onde estava.
- Campos só ficam vermelhos depois que você mexe neles, e o tamanho de texto do celular passa a valer.
- A tela de entrada abre mais rápido.

## 0.14.0 (12/11/2026)

- Tributação com tipo de imunidade, exigibilidade suspensa, benefício municipal, exportação e compra governamental.
- Nota avulsa com descontos, informações complementares, tomador no exterior, obra, evento, dedução da base, intermediário e destinatário.
- Campos obrigatórios marcados com asterisco, e a nota avulsa mostra o que falta antes de emitir.

## 0.13.3 (12/11/2026)

- A tributação com IBS/CBS salva nos serviços que pedem o tipo de operação (como 17.12): escolha o tipo na tela.
- Um indicador da operação antigo, que o sistema não emite, é trocado sozinho e não impede mais salvar.

## 0.13.2 (12/11/2026)

- Com várias empresas, o seletor do topo e Configurações → Empresas têm busca por nome ou CNPJ.

## 0.13.1 (11/11/2026)

- A recusa E0116 explica quando a prefeitura ainda não liberou a empresa no sistema nacional (alguns municípios só liberam o MEI e o Simples Nacional).

## 0.13.0 (11/11/2026)

- Instalação própria: emita por várias empresas no mesmo sistema, cada uma com o certificado dela ou por procuração.
- A nota avulsa mostra no fim os tributos, as retenções e o valor líquido da nota.
- A atualização pela tela não fica mais reiniciando sem parar quando a cópia do sistema está em outro ramo do git.

## 0.12.2 (10/11/2026)

- Na hospedagem, a tela de primeiro acesso avisa que o link para criar o administrador foi enviado para o e-mail usado
  na assinatura: por segurança, só quem recebeu o link consegue criar o administrador.

## 0.12.1 (07/11/2026)

- Ao digitar o CEP no cadastro do cliente ou na nota avulsa, rua, bairro e município são preenchidos sozinhos.
- Explicações mais claras para as recusas da Sefin, inclusive E0116 (falta a inscrição municipal).

## 0.12.0 (05/11/2026)

- Na nota avulsa, o endereço do tomador aparece logo abaixo do CNPJ/CPF, já preenchido com o do cadastro ou com o
  que veio da Receita. Clique para abrir e corrigir: o que você mudar fica salvo no cadastro do cliente.
- No campo CNPJ/CPF da nota avulsa dá para digitar o nome ou parte do número: aparecem os clientes do cadastro para
  escolher. Um tomador novo com nome, como um CPF, passa a entrar nos clientes ao conferir a nota.
- Uma etiqueta avisa quando o tomador está sem endereço ou com o endereço incompleto. Para CPF, o endereço é opcional.
- Nota recusada na homologação agora avisa que o cadastro das empresas no ambiente de testes do governo costuma estar
  incompleto: recusas sobre a inscrição municipal ou o estabelecimento no município podem não acontecer em produção.
- Explicação e "Como resolver" para as recusas E0120 (inscrição municipal fora do cadastro nacional) e E0084 (CNPJ
  sem estabelecimento no município).

## 0.11.1 (03/11/2026)

- Corrigida a mensagem "O Ambiente Nacional (ADN) recusou a consulta" ao atualizar a situação das notas. O Ambiente
  Nacional mudou a forma de responder em 03/11/2026 e o sistema passou a se identificar do jeito novo.

## 0.11.0 (02/11/2026)

- Desfazer e refazer na tabela, como no Excel: Ctrl+Z volta a última alteração e Ctrl+Y a refaz. Também há dois
  botões no começo da barra da tabela, que mostram o que vão desfazer.
- Vale para digitar, colar, preencher pela alça, limpar células, incluir e excluir linhas, ordenar e importar
  planilha. Uma linha excluída volta com a última emissão dela.

## 0.10.0 (31/10/2026)

- Novo ícone de atualizações no topo: mostra a sua versão e o que mudou em cada uma.
- Na instalação própria pelo iniciar.bat, o administrador atualiza com um clique e pode deixar o sistema se
  atualizar sozinho ao iniciar.

## 0.9.0 (29/10/2026)

- Com o sistema suspenso, “Continuar e assinar” reativa a qualquer momento.
- Depois da suspensão, as notas ficam disponíveis para consulta e download por 35 dias.

## 0.8.0 (28/10/2026)

- Antes do fim do período de teste, o administrador confirma se quer continuar com a assinatura.

## 0.7.1 (28/10/2026)

- O PDF da nota é gerado na hora do download e ocupa bem menos espaço.
- Dá para baixar de uma vez todas as notas do filtro (até 20.000).

## 0.7.0 (27/10/2026)

- Tela de tributação na mesma ordem e com os mesmos nomes do Emissor Nacional.
- Busca do código de serviço na lista nacional, com o NBS e a classificação do IBS/CBS sugeridos.
- Aviso quando a prefeitura não aceita o código de serviço escolhido.

## 0.6.2 (27/10/2026)

- Correção: quando o número da DPS já tinha sido usado por outro sistema, a nota dele não é mais registrada como
  emitida aqui.

## 0.6.1 (27/10/2026)

- Ao passar a empresa para ME/EPP, o sistema pede o % aproximado dos tributos do Simples.

## 0.6.0 (23/10/2026)

- Variáveis na descrição, como {mes} e {ano}, trocadas pela data da emissão.
- Exportação das notas filtradas para Excel.
- Na nota avulsa, o CNPJ é buscado na Receita e o cliente pode ser escolhido pelo nome.

## 0.5.3 (22/10/2026)

- A Produção passa sozinha ao novo leiaute da NFS-e (NT 009) em 01/12/2026.

## 0.5.2 (22/10/2026)

- Homologação no novo leiaute da NFS-e (NT 009), em uso na Produção Restrita desde 20/10/2026.

## 0.5.1 (21/10/2026)

- Na hospedagem, o administrador acessa a assinatura (cartão e faturas) pelo topo da tela.

## 0.5.0 (18/10/2026)

- “Esqueci minha senha”: o link para criar uma senha nova chega por e-mail.

## 0.4.2 (13/10/2026)

- Aviso “ligando o sistema” enquanto o servidor da hospedagem acorda.

## 0.4.1 (12/10/2026)

- Todos os CST do PIS/COFINS disponíveis na tributação.

## 0.4.0 (12/10/2026)

- Configurações reorganizadas: dados da empresa numa seção e todas as tributações em outra.

## 0.3.0 (11/10/2026)

- Alíquotas e retenções (ISS retido, PIS/COFINS, IRRF, CSLL e INSS) na tributação.
- Aviso para conferir a alíquota do ISS retido a cada emissão.

## 0.2.0 (11/10/2026)

- Grupo IBS/CBS opcional na nota.
- Abas na tabela, cada uma com a sua tributação e os seus clientes.
- Nota avulsa, para emitir uma nota fora da tabela.
- CNPJ alfanumérico aceito.

## 0.1.0 (10/10/2026)

- Primeira versão publicada: emissão em lote, cancelamento, situação das notas pelo Ambiente Nacional, login com
  verificação em duas etapas e usuários administrador e operador.
