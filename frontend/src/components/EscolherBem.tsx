import { useQuery } from "@tanstack/react-query";
import { api, type Bem, type TipoBem } from "../api";

/** Bens do cadastro da empresa (página Bens). */
export function useBens() {
  return useQuery({ queryKey: ["bens"], queryFn: () => api.get<Bem[]>("/api/bens") });
}

/** Na nota avulsa: preenche os campos do imóvel ou do equipamento com um bem do cadastro. */
export function EscolherBem({ tipo, aoEscolher }: { tipo: TipoBem; aoEscolher: (b: Bem) => void }) {
  const bens = (useBens().data ?? []).filter((b) => b.tipo === tipo);
  if (!bens.length) return null;
  return (
    <label className="campo" style={{ maxWidth: 420, marginBottom: 14 }}>
      <span>Preencher com um bem cadastrado</span>
      <select
        value=""
        onChange={(e) => {
          const b = bens.find((x) => String(x.id) === e.target.value);
          if (b) aoEscolher(b);
        }}
      >
        <option value="">Escolha</option>
        {bens.map((b) => (
          <option key={b.id} value={b.id}>
            {b.nome}
          </option>
        ))}
      </select>
    </label>
  );
}
