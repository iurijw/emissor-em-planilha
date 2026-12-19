<h3 align="left">
  <img src="frontend/public/logo.svg" alt="Logo do Emissor em Planilha" width="52" height="52" align="left" hspace="10">
  Emissor em Planilha
  <br><sub>Emissor de NFS-e Nacional gratuito e de código aberto</sub>
</h3>

Emita dezenas de <strong>notas fiscais de serviço (NFS-e)</strong> de uma vez, a partir de uma planilha que funciona como o Excel, sem preencher nota por nota no Emissor Nacional do gov.br.

<p align="left">
  <a href="https://github.com/iurijw/emissor-em-planilha/releases/latest"><img src="https://img.shields.io/github/v/release/iurijw/emissor-em-planilha?label=vers%C3%A3o&color=0098D7" alt="Versão mais recente"></a>
  <a href="https://github.com/iurijw/emissor-em-planilha/actions/workflows/testes.yml"><img src="https://img.shields.io/github/actions/workflow/status/iurijw/emissor-em-planilha/testes.yml?branch=main&label=testes" alt="Testes"></a>
  <a href="LICENSE"><img src="https://img.shields.io/badge/licen%C3%A7a-AGPL--3.0-020202" alt="Licença AGPL-3.0"></a>
  <a href="https://emissoremplanilha.com"><img src="https://img.shields.io/badge/hospedado-emissoremplanilha.com-0098D7" alt="Versão hospedada"></a>
</p>

<p align="left">
  <img src="docs/img/demo-emissao.gif" alt="Demonstração: edição em massa na tabela, colagem do Excel, emissão de 10 notas com uma rejeição explicada, download dos PDFs e o DANFSe gerado" width="900">
</p>

> [!TIP]
> **Não quer instalar nada?** Use pronto no navegador em **[emissoremplanilha.com](https://emissoremplanilha.com)**, por R$ 59,90/mês.

## Recursos

<table>
<tr>
<th align="left">Planilha</th>
<th align="left">Emissão</th>
<th align="left">Notas emitidas</th>
<th align="left">Integração</th>
</tr>
<tr>
<td valign="top" width="25%">

📊 Planilha tipo Excel<br>
🗂 Abas com tributação<br>
🔤 Variáveis na descrição<br>
📥 Importar e exportar<br>
🧭 Configuração guiada<br>
🏢 Cadastro pelo CNPJ

</td>
<td valign="top" width="25%">

✅ Conferência prévia<br>
🧪 Homologação<br>
🚀 Emissão em lote<br>
📝 Nota avulsa<br>
🧾 IBS e CBS

</td>
<td valign="top" width="25%">

💡 Erros explicados<br>
📄 XML e DANFSe em PDF<br>
📈 Relatório em Excel<br>
❌ Cancelamento em lote<br>
🔄 Sincronização

</td>
<td valign="top" width="25%">

👥 Várias empresas<br>
🧩 API REST<br>
🔔 Webhooks<br>
🔌 Asaas e Stripe<br>
🔐 Certificado A1

</td>
</tr>
</table>

## Instalação

Grátis, sem mensalidade e sem limite de notas. Instale num computador do escritório; os outros acessam pelo navegador.

### 1. Baixe o projeto

| Forma | Como |
|---|---|
| **ZIP** | Baixe a [versão mais recente](https://github.com/iurijw/emissor-em-planilha/releases/latest) ou use **Code → Download ZIP** no topo desta página. Depois extraia a pasta. |
| **Git** | `git clone https://github.com/iurijw/emissor-em-planilha.git` |

### 2. Inicie o sistema

**Windows**

1. Instale o [uv](https://docs.astral.sh/uv/getting-started/installation/) no PowerShell:
   `powershell -ExecutionPolicy ByPass -c "irm https://astral.sh/uv/install.ps1 | iex"`
2. Instale o [Node.js](https://nodejs.org/) LTS: `winget install OpenJS.NodeJS.LTS`
3. Dê dois cliques em `iniciar.bat` e deixe a janela aberta. A primeira vez leva cerca de 1 minuto.
4. Se o Windows perguntar, permita o acesso em redes privadas.

**Docker** (Windows, Linux ou macOS)

```bash
docker compose up -d
```

Os dados ficam na pasta `data`, que é a que vai no backup.

### 3. Configure

1. Abra `http://localhost:8000`, ou `http://<nome-do-computador>:8000` nos outros computadores da mesma rede.
2. Crie o usuário administrador.
3. Envie o certificado digital A1 (`.pfx` ou `.p12`) e, se tiver, XMLs de notas já emitidas.
4. Comece em **Homologação** e só mude para Produção depois de testar.

Para atualizar, use o ícone de seta no topo do sistema. Mais detalhes no **[guia completo](docs/guia.md#instalação)**.

<details>
<summary><strong>Estrutura do projeto</strong></summary>

```
emissor-em-planilha/
├── backend/                 API em Python (FastAPI)
│   ├── src/emissor/
│   │   ├── api/             rotas HTTP (tela e API de integração /api/v1)
│   │   ├── nfse/            DPS, assinatura XML, XSD, cliente da Sefin Nacional e DANFSe
│   │   ├── services/        emissão em lote, clientes, tributações, eventos, webhooks e importação
│   │   └── data/            municípios IBGE, serviços nacionais, países, moedas e novidades
│   ├── scripts/             geração da lista de serviços nacionais
│   └── tests/               testes com Sefin simulada
├── frontend/                interface em React + TypeScript (Vite)
│   ├── public/              logo, ícones e service worker
│   └── src/
│       ├── pages/           Emitir, Emissões, Clientes, Configurações...
│       └── components/
├── docs/
│   ├── guia.md              guia completo
│   ├── desenvolvimento/     arquitetura e decisões, por assunto
│   ├── img/                 capturas de tela
│   └── video/               demonstrações em MP4
├── CLAUDE.md                regras e armadilhas para quem desenvolve
├── Dockerfile
├── docker-compose.yaml
└── iniciar.bat              inicialização no Windows
```

</details>

## Links

[Guia completo](docs/guia.md) | [Relatar problema](https://github.com/iurijw/emissor-em-planilha/issues/new/choose) | [Contribuir](CONTRIBUTING.md) | [Segurança](SECURITY.md)

> [!WARNING]
> Projeto independente, **sem vínculo** com a Receita Federal, o Comitê Gestor da NFS-e ou a Sefin Nacional. Notas em
> Produção têm validade jurídica: teste em homologação e confira os padrões fiscais com o seu contador.

Software livre sob a licença [GNU AGPL-3.0](LICENSE).
