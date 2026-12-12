// Confere se os gerenciadores de senhas (Chrome/Google, Safari/iCloud, Firefox, Bitwarden, 1Password, LastPass, Enpass...)
// reconhecem os campos das telas de acesso: primeiro acesso, entrar, código do 2FA, esqueci a senha, convite e Minha
// conta (trocar a senha, ligar e desligar o 2FA). Também confere que as senhas que não são de login (certificado) ficam
// fora dos gerenciadores.
//
// Duas fontes:
//  1. os avisos do próprio Chrome (Audits.issueAdded, os mesmos do painel Issues do DevTools, como "A form field element
//     has neither an id nor a name attribute");
//  2. regras nossas: id ou name em todo campo, id único, autocomplete certo, usuário e senha no mesmo <form>.
//
// Uso (com o sistema rodando, banco novo, sem nenhum usuário; ver o job "acesso" em .github/workflows/testes.yml):
//   EMISSOR_URL=http://127.0.0.1:8123 EMISSOR_DATA_DIR=/tmp/dados node scripts/formularios-de-acesso.mjs
// Precisa do pacote playwright (no CI: npm i --no-save playwright) e do Chromium dele.
import { execFileSync } from "node:child_process";
import { createHmac } from "node:crypto";
import { createRequire } from "node:module";
import { join } from "node:path";

// require (e não import) para achar também um playwright instalado fora do projeto (NODE_PATH).
const { chromium } = createRequire(import.meta.url)("playwright");

const URL_BASE = process.env.EMISSOR_URL ?? "http://127.0.0.1:8123";
const DADOS = process.env.EMISSOR_DATA_DIR;
const EMAIL = "admin@exemplo.com.br";
const SENHA = "senha-de-teste-123";
const falhas = [];

// O que cada tela precisa ter: autocomplete -> quantos campos (no mínimo).
const TELAS = {
  "primeiro acesso": { username: 1, "new-password": 2 },
  "configuração inicial (certificado)": {},
  entrar: { username: 1, "current-password": 1 },
  "entrar com 2FA": { username: 1, "current-password": 1, "one-time-code": 1 },
  "esqueci a senha": { username: 1 },
  convite: { username: 1, "new-password": 2 },
  "minha conta": { username: 1, "current-password": 1, "new-password": 2 },
  "ativar 2FA (senha)": { username: 2, "current-password": 2 },
  "desligar 2FA": { username: 2, "current-password": 2, "one-time-code": 1 },
};

function totp(segredo) {
  const alfabeto = "ABCDEFGHIJKLMNOPQRSTUVWXYZ234567";
  let bits = "";
  for (const c of segredo.replace(/=+$/, "").toUpperCase()) bits += alfabeto.indexOf(c).toString(2).padStart(5, "0");
  const chave = Buffer.from(bits.match(/.{8}/g).map((b) => parseInt(b, 2)));
  const passo = Buffer.alloc(8);
  passo.writeBigUInt64BE(BigInt(Math.floor(Date.now() / 1000 / 30)));
  const h = createHmac("sha1", chave).update(passo).digest();
  const o = h[h.length - 1] & 0xf;
  return String((h.readUInt32BE(o) & 0x7fffffff) % 1_000_000).padStart(6, "0");
}

async function conferir(pagina, avisos, tela) {
  // O Chrome junta os avisos de formulário depois que o DOM assenta.
  await pagina.waitForTimeout(1500);
  const campos = await pagina.evaluate(() =>
    [...document.querySelectorAll("input, select, textarea")]
      .filter((el) => el.type !== "file" && (el.offsetParent !== null || el.autocomplete === "username"))
      .map((el) => ({
        tag: el.tagName.toLowerCase(),
        type: el.getAttribute("type") ?? "",
        id: el.id,
        name: el.getAttribute("name") ?? "",
        autocomplete: el.getAttribute("autocomplete") ?? "",
        form: el.form ? [...document.forms].indexOf(el.form) : -1,
        ignorar: el.hasAttribute("data-1p-ignore") && el.hasAttribute("data-lpignore") && el.hasAttribute("data-bwignore"),
        rotulo: (el.labels?.[0]?.textContent ?? el.getAttribute("aria-label") ?? "").trim().slice(0, 40),
      })),
  );
  const erro = (m) => falhas.push(`[${tela}] ${m}`);
  const ids = new Map();
  for (const c of campos) {
    const nome = `${c.tag}[type=${c.type}] "${c.rotulo}"`;
    if (!c.id && !c.name) erro(`${nome} sem id nem name`);
    if (c.id) ids.set(c.id, (ids.get(c.id) ?? 0) + 1);
    if (c.type === "password") {
      const login = ["current-password", "new-password"].includes(c.autocomplete);
      if (!login) erro(`${nome} com autocomplete "${c.autocomplete}"`);
      const deLogin = /senha/i.test(c.rotulo) && !/certificado/i.test(c.rotulo);
      if (!deLogin && !c.ignorar) erro(`${nome} não é senha de login e não tem os sinais para os gerenciadores ignorarem`);
      if (deLogin && c.ignorar) erro(`${nome} é senha de login e está escondida dos gerenciadores`);
      if (deLogin && !campos.some((u) => u.autocomplete === "username" && u.form === c.form && c.form >= 0))
        erro(`${nome} sem campo de usuário (autocomplete="username") no mesmo <form>`);
    }
  }
  for (const [id, n] of ids) if (n > 1) erro(`id "${id}" repetido ${n} vezes`);
  for (const [ac, minimo] of Object.entries(TELAS[tela])) {
    const n = campos.filter((c) => c.autocomplete === ac).length;
    if (n < minimo) erro(`esperava ${minimo} campo(s) com autocomplete="${ac}", achou ${n}`);
  }
  const popovers = await pagina.evaluate(() =>
    [...document.querySelectorAll(":popover-open")].map((el) => el.id || el.className || el.tagName.toLowerCase()),
  );
  if (popovers.length) erro(`popover aberto com a tela parada (o Enpass some dos campos): ${popovers.join(", ")}`);
  for (const a of avisos.splice(0)) erro(`aviso do Chrome: ${a}`);
  console.log(`${tela}: ${campos.length} campos conferidos`);
}

// O Chromium completo (não o headless-shell padrão do Playwright): só ele tem o preenchimento automático que gera os
// avisos de formulário.
const navegador = await chromium.launch({ channel: "chromium" });
const contexto = await navegador.newContext();
const pagina = await contexto.newPage();
const cdp = await contexto.newCDPSession(pagina);
const avisos = [];
cdp.on("Audits.issueAdded", ({ issue }) => {
  const d = issue.details?.genericIssueDetails;
  if (issue.code === "GenericIssue" && d?.errorType?.startsWith("Form")) avisos.push(`${d.errorType} ${d.violatingNodeAttribute ?? ""}`.trim());
});
await cdp.send("Audits.enable");
const api = async (metodo, caminho, dados) => {
  const r = await pagina.request.fetch(URL_BASE + caminho, { method: metodo, data: dados });
  if (!r.ok()) throw new Error(`${metodo} ${caminho}: ${r.status()} ${await r.text()}`);
  return r.json();
};
const abrir = async (hash) => {
  await pagina.goto(`${URL_BASE}/${hash}`);
  await pagina.reload();
  await pagina.waitForLoadState("networkidle");
};

try {
  await abrir("");
  await pagina.getByRole("button", { name: /Criar administrador/ }).waitFor();
  await conferir(pagina, avisos, "primeiro acesso");
  await pagina.locator("#primeiro-acesso-email").fill(EMAIL);
  await pagina.locator("#nova-senha").fill(SENHA);
  await pagina.locator("#confirmar-senha").fill(SENHA);
  await pagina.getByRole("button", { name: /Criar administrador/ }).click();
  await pagina.locator("input[type=password]").first().waitFor();
  await conferir(pagina, avisos, "configuração inicial (certificado)");

  // Minha conta só abre com a configuração inicial concluída, que pede um certificado: marca direto no banco.
  if (!DADOS) throw new Error("Defina EMISSOR_DATA_DIR (a pasta de dados do sistema em teste).");
  execFileSync("python3", ["-c", "import sqlite3,sys; c=sqlite3.connect(sys.argv[1]); c.execute('update configuracao set onboarding_concluido=1'); c.commit()", join(DADOS, "emissor.db")]);

  await abrir("#/conta");
  await pagina.locator("#senha-atual").waitFor();
  await conferir(pagina, avisos, "minha conta");
  await pagina.getByRole("button", { name: /Ativar com aplicativo autenticador/ }).click();
  await pagina.locator("#ativar-2fa-senha").waitFor();
  await conferir(pagina, avisos, "ativar 2FA (senha)");

  const { segredo } = await api("POST", "/api/auth/2fa/iniciar", { senha: SENHA });
  await api("POST", "/api/auth/2fa/ativar", { codigo: totp(segredo) });
  await abrir("#/conta");
  await pagina.getByRole("button", { name: /Desativar/ }).first().click();
  await pagina.locator("#desligar-2fa-senha").waitFor();
  await conferir(pagina, avisos, "desligar 2FA");

  const { link } = await api("POST", "/api/usuarios", { email: "operador@exemplo.com.br", papel: "operador" });
  await api("POST", "/api/auth/sair");
  await abrir(link.replace(/^\//, ""));
  await pagina.locator("#convite-email").waitFor({ state: "attached" });
  await pagina.locator("#nova-senha").waitFor();
  await conferir(pagina, avisos, "convite");

  await abrir("#/emitir");
  await pagina.locator("#entrar-senha").waitFor();
  await conferir(pagina, avisos, "entrar");
  await pagina.locator("#entrar-email").fill(EMAIL);
  await pagina.locator("#entrar-senha").fill(SENHA);
  await pagina.getByRole("button", { name: "Entrar" }).click();
  await pagina.locator("#entrar-codigo").waitFor();
  await conferir(pagina, avisos, "entrar com 2FA");
  await pagina.getByRole("button", { name: "Voltar" }).click();

  await pagina.getByRole("button", { name: /Esqueci/ }).click();
  await pagina.locator("#esqueci-email").waitFor();
  await conferir(pagina, avisos, "esqueci a senha");
} catch (e) {
  falhas.push(`o roteiro parou: ${e.message}`);
  await pagina.screenshot({ path: "formularios-de-acesso-falha.png", fullPage: true }).catch(() => {});
} finally {
  await navegador.close();
}

if (falhas.length) {
  console.error(`\n${falhas.length} problema(s) para os gerenciadores de senhas:\n- ${falhas.join("\n- ")}`);
  process.exit(1);
}
console.log("\nTodas as telas de acesso estão prontas para os gerenciadores de senhas.");
