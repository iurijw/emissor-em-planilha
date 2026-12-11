// Telas de acesso: login (com 2FA), "esqueci minha senha", primeiro acesso (cria o administrador) e
// convite/redefinição de senha.
import { useQueryClient } from "@tanstack/react-query";
import { useEffect, useState, type FormEvent, type ReactNode } from "react";
import { api, ApiError, type Sessao } from "../api";
import { ErroCaixa, Logo, Spinner } from "../ui";
import { LinkSuporte } from "../components/Suporte";

export const SENHA_MIN = 10;

function Moldura({ titulo, subtitulo, children }: { titulo: string; subtitulo?: ReactNode; children: ReactNode }) {
  return (
    <div className="acesso">
      <div className="acesso__cartao">
        <div className="marca acesso__marca">
          <Logo />
          <span>Emissor em Planilha</span>
        </div>
        <h1 className="titulo">{titulo}</h1>
        {subtitulo && <p className="subtitulo">{subtitulo}</p>}
        {children}
        <LinkSuporte />
      </div>
    </div>
  );
}

/** Depois de entrar: recarrega a sessão e todos os dados. */
function useAoEntrar() {
  const qc = useQueryClient();
  return async () => {
    await qc.resetQueries();
  };
}

export function tokenDaUrl(): string {
  return new URLSearchParams(location.hash.split("?")[1] || "").get("token") || "";
}

/** Tira o token do endereço (e do histórico) e volta à tela principal. */
function limparHash() {
  history.replaceState(null, "", location.pathname + location.search + "#/emitir");
  window.dispatchEvent(new HashChangeEvent("hashchange"));
}

export function TelaLogin({ sessao }: { sessao: Sessao }) {
  const aoEntrar = useAoEntrar();
  const [email, setEmail] = useState("");
  const [senha, setSenha] = useState("");
  const [codigo, setCodigo] = useState("");
  const [pedeCodigo, setPedeCodigo] = useState(false);
  const [erro, setErro] = useState<unknown>(null);
  const [ocupado, setOcupado] = useState(false);
  const [esqueci, setEsqueci] = useState(false);

  async function enviar(e: FormEvent) {
    e.preventDefault();
    setErro(null);
    setOcupado(true);
    try {
      await api.post("/api/auth/entrar", { email, senha, codigo: pedeCodigo ? codigo : null });
      await aoEntrar();
    } catch (err) {
      if (err instanceof ApiError && err.corpo?.precisa_codigo) {
        // Primeira resposta com senha certa só pede o código: não é erro.
        if (pedeCodigo) setErro(err);
        setPedeCodigo(true);
        setCodigo("");
      } else setErro(err);
    } finally {
      setOcupado(false);
    }
  }

  if (esqueci) return <TelaEsqueci emailInicial={email} voltar={() => setEsqueci(false)} />;

  return (
    <Moldura titulo="Entrar" subtitulo={sessao.suspenso ? <AvisoSuspenso sessao={sessao} /> : undefined}>
      <form className="acesso__form" onSubmit={enviar}>
        <label className="campo">
          <span>E-mail</span>
          <input type="email" id="entrar-email" name="email" autoComplete="username" value={email} onChange={(e) => setEmail(e.target.value)} required autoFocus={!pedeCodigo} readOnly={pedeCodigo} />
        </label>
        <label className="campo">
          <span>Senha</span>
          <input type="password" id="entrar-senha" name="senha" autoComplete="current-password" value={senha} onChange={(e) => setSenha(e.target.value)} required readOnly={pedeCodigo} />
        </label>
        {pedeCodigo && (
          <label className="campo">
            <span>Código do aplicativo autenticador</span>
            <input
              className="num"
              id="entrar-codigo"
              name="codigo"
              inputMode="numeric"
              autoComplete="one-time-code"
              value={codigo}
              onChange={(e) => setCodigo(e.target.value)}
              required
              autoFocus
            />
            <small>Os 6 dígitos que aparecem no aplicativo agora. Sem o celular, use um dos códigos de recuperação.</small>
          </label>
        )}
        <ErroCaixa erro={erro} />
        <button className="btn btn--primario btn--grande" disabled={ocupado}>
          {ocupado && <Spinner />} {pedeCodigo ? "Confirmar" : "Entrar"}
        </button>
        {pedeCodigo && (
          <button type="button" className="btn btn--fantasma" onClick={() => { setPedeCodigo(false); setErro(null); }}>
            Voltar
          </button>
        )}
        {!pedeCodigo &&
          (sessao.recuperacao_email ? (
            <p className="acesso__dica">
              <button type="button" className="link" onClick={() => { setErro(null); setEsqueci(true); }}>
                Esqueci minha senha
              </button>
            </p>
          ) : (
            <p className="acesso__dica">Esqueceu a senha? Peça a um administrador para redefinir o seu acesso.</p>
          ))}
      </form>
    </Moldura>
  );
}

function TelaEsqueci({ emailInicial, voltar }: { emailInicial: string; voltar: () => void }) {
  const [email, setEmail] = useState(emailInicial);
  const [enviado, setEnviado] = useState<string | null>(null);
  const [erro, setErro] = useState<unknown>(null);
  const [ocupado, setOcupado] = useState(false);

  async function enviar(e: FormEvent) {
    e.preventDefault();
    setErro(null);
    setOcupado(true);
    try {
      const r = await api.post<{ mensagem: string }>("/api/auth/esqueci", { email });
      setEnviado(r.mensagem);
    } catch (err) {
      setErro(err);
    } finally {
      setOcupado(false);
    }
  }

  if (enviado)
    return (
      <Moldura titulo="Confira o seu e-mail">
        <div className="acesso__form">
          <div className="info-caixa" role="status">
            <span>{enviado}</span>
          </div>
          <p className="acesso__dica">
            O link vale por 1 hora. Se usar a verificação em duas etapas, o código do aplicativo também será pedido.
          </p>
          <button type="button" className="btn btn--grande" onClick={voltar}>
            Voltar para o login
          </button>
        </div>
      </Moldura>
    );

  return (
    <Moldura titulo="Redefinir a senha" subtitulo="Informe o e-mail do seu acesso para receber um link. A senha atual continua valendo até você criar a nova.">
      <form className="acesso__form" onSubmit={enviar}>
        <label className="campo">
          <span>E-mail</span>
          <input type="email" id="esqueci-email" name="email" autoComplete="username" value={email} onChange={(e) => setEmail(e.target.value)} required autoFocus />
        </label>
        <ErroCaixa erro={erro} />
        <button className="btn btn--primario btn--grande" disabled={ocupado}>
          {ocupado && <Spinner />} Enviar link
        </button>
        <button type="button" className="btn btn--fantasma" onClick={voltar}>
          Voltar
        </button>
      </form>
    </Moldura>
  );
}

function CamposSenha(props: { senha: string; setSenha: (s: string) => void; confirma: string; setConfirma: (s: string) => void }) {
  const curta = props.senha.length > 0 && props.senha.length < SENHA_MIN;
  const diferente = props.confirma.length > 0 && props.confirma !== props.senha;
  return (
    <>
      <label className={`campo ${curta ? "campo--erro" : ""}`}>
        <span>Senha</span>
        <input type="password" id="nova-senha" name="nova-senha" autoComplete="new-password" value={props.senha} onChange={(e) => props.setSenha(e.target.value)} required minLength={SENHA_MIN} />
        <small>Pelo menos {SENHA_MIN} caracteres. Uma frase fácil de lembrar funciona bem.</small>
      </label>
      <label className={`campo ${diferente ? "campo--erro" : ""}`}>
        <span>Repita a senha</span>
        <input type="password" id="confirmar-senha" name="confirmar-senha" autoComplete="new-password" value={props.confirma} onChange={(e) => props.setConfirma(e.target.value)} required />
        {diferente && <span className="campo__erro">As senhas não conferem.</span>}
      </label>
    </>
  );
}

export function TelaPrimeiroAcesso({ sessao }: { sessao: Sessao }) {
  const aoEntrar = useAoEntrar();
  const [token, setToken] = useState(tokenDaUrl());
  const [nome, setNome] = useState("");
  const [email, setEmail] = useState("");
  const [senha, setSenha] = useState("");
  const [confirma, setConfirma] = useState("");
  const [erro, setErro] = useState<unknown>(null);
  const [ocupado, setOcupado] = useState(false);
  const pedeToken = !sessao.primeiro_acesso_sem_codigo && !tokenDaUrl();
  const porEmail = !!sessao.primeiro_acesso_por_email;

  async function enviar(e: FormEvent) {
    e.preventDefault();
    if (senha !== confirma) return;
    setErro(null);
    setOcupado(true);
    try {
      await api.post("/api/auth/primeiro-acesso", { token: token || null, nome, email, senha });
      await aoEntrar();
      limparHash();
    } catch (err) {
      setErro(err);
    } finally {
      setOcupado(false);
    }
  }

  return (
    <Moldura
      titulo="Criar o administrador"
      subtitulo="Primeiro acesso: este usuário cuida do certificado, das configurações e dos demais usuários."
    >
      <form className="acesso__form" onSubmit={enviar}>
        {pedeToken && porEmail && (
          <div className="info-caixa" role="status">
            <div>
              <strong style={{ display: "block", marginBottom: 4 }}>O link para criar o administrador foi enviado por e-mail.</strong>
              Por segurança, só quem recebeu esse link consegue criar o administrador. Procure o e-mail “Seu Emissor em Planilha
              está pronto: crie o administrador”, enviado para o endereço usado na assinatura, e clique em “Criar o
              administrador”. Não achou? Confira a caixa de spam e a de promoções.
            </div>
          </div>
        )}
        {pedeToken && (
          <label className="campo">
            <span>Código de primeiro acesso</span>
            <input className="num" id="primeiro-acesso-codigo" name="codigo-primeiro-acesso" value={token} onChange={(e) => setToken(e.target.value.trim())} required autoComplete="off" />
            {porEmail ? (
              <small>Abrindo o link do e-mail, o código já vem preenchido e este campo some.</small>
            ) : (
              <small>
                Está no arquivo <code>data/primeiro-acesso.txt</code> do servidor e na janela onde o Emissor foi iniciado.
                Abrindo o sistema no próprio servidor (endereço 127.0.0.1), o código não é pedido.
              </small>
            )}
          </label>
        )}
        <label className="campo">
          <span>Seu nome</span>
          <input id="primeiro-acesso-nome" name="nome" autoComplete="name" value={nome} onChange={(e) => setNome(e.target.value)} />
        </label>
        <label className="campo">
          <span>E-mail (é o seu login)</span>
          <input type="email" id="primeiro-acesso-email" name="email" autoComplete="username" value={email} onChange={(e) => setEmail(e.target.value)} required />
        </label>
        <CamposSenha senha={senha} setSenha={setSenha} confirma={confirma} setConfirma={setConfirma} />
        <ErroCaixa erro={erro} />
        <button className="btn btn--primario btn--grande" disabled={ocupado || senha !== confirma}>
          {ocupado && <Spinner />} Criar administrador e entrar
        </button>
      </form>
    </Moldura>
  );
}

export function TelaConvite() {
  const aoEntrar = useAoEntrar();
  const [token] = useState(tokenDaUrl);
  const [info, setInfo] = useState<{ email: string; nome: string; finalidade: string; pede_codigo?: boolean } | null>(null);
  const [erroInfo, setErroInfo] = useState<unknown>(null);
  const [nome, setNome] = useState("");
  const [senha, setSenha] = useState("");
  const [confirma, setConfirma] = useState("");
  const [codigo, setCodigo] = useState("");
  const [erro, setErro] = useState<unknown>(null);
  const [ocupado, setOcupado] = useState(false);

  useEffect(() => {
    api
      .post<{ email: string; nome: string; finalidade: string; pede_codigo?: boolean }>("/api/auth/convite/ver", { token })
      .then((i) => {
        setInfo(i);
        setNome(i.nome);
      })
      .catch(setErroInfo);
  }, [token]);

  async function enviar(e: FormEvent) {
    e.preventDefault();
    if (senha !== confirma) return;
    setErro(null);
    setOcupado(true);
    try {
      await api.post("/api/auth/convite", { token, senha, nome, codigo: info?.pede_codigo ? codigo : null });
      await aoEntrar();
      limparHash();
    } catch (err) {
      setErro(err);
    } finally {
      setOcupado(false);
    }
  }

  if (erroInfo)
    return (
      <Moldura titulo="Link inválido">
        <ErroCaixa erro={erroInfo} />
        <p style={{ marginTop: 16 }}>
          <a href="#/emitir" onClick={() => setTimeout(() => location.reload(), 0)}>Ir para o login</a>
        </p>
      </Moldura>
    );
  if (!info) return <div className="carregando">Carregando…</div>;
  const recuperacao = info.finalidade === "recuperacao";
  const redefinicao = recuperacao || info.finalidade === "redefinicao";
  const aviso = recuperacao
    ? "A senha anterior deixa de valer quando você salvar a nova."
    : redefinicao
      ? "A senha anterior não vale mais."
      : "Este link só pode ser usado uma vez.";
  return (
    <Moldura
      titulo={redefinicao ? "Definir nova senha" : "Criar sua senha"}
      subtitulo={
        <>
          Acesso de <strong>{info.email}</strong>. {aviso}
        </>
      }
    >
      <form className="acesso__form" onSubmit={enviar}>
        {!redefinicao && (
          <label className="campo">
            <span>Seu nome</span>
            <input id="convite-nome" name="nome" autoComplete="name" value={nome} onChange={(e) => setNome(e.target.value)} />
          </label>
        )}
        <input type="email" id="convite-email" name="email" autoComplete="username" value={info.email} readOnly hidden />
        <CamposSenha senha={senha} setSenha={setSenha} confirma={confirma} setConfirma={setConfirma} />
        {info.pede_codigo && (
          <label className="campo">
            <span>Código do aplicativo autenticador</span>
            <input className="num" id="convite-codigo" name="codigo" inputMode="numeric" autoComplete="one-time-code" value={codigo} onChange={(e) => setCodigo(e.target.value)} required />
            <small>A verificação em duas etapas continua ativa. Sem o celular, use um código de recuperação ou peça ao administrador para desativá-la.</small>
          </label>
        )}
        <ErroCaixa erro={erro} />
        <button className="btn btn--primario btn--grande" disabled={ocupado || senha !== confirma}>
          {ocupado && <Spinner />} Salvar senha e entrar
        </button>
      </form>
    </Moldura>
  );
}

export function AvisoSuspenso({ sessao }: { sessao: Sessao }) {
  return (
    <span>
      A assinatura está suspensa. Dá para entrar, consultar e baixar as notas já emitidas, mas não emitir nem cancelar.
      {sessao.url_assinatura && (
        <>
          {" "}
          <a href={sessao.url_assinatura} target="_blank" rel="noreferrer">
            Regularizar a assinatura
          </a>
          .
        </>
      )}
    </span>
  );
}
