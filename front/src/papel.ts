// Em que papel esta tela está (#122): a mesma conta pode ser Caminhoneiro, Gestor de uma Empresa, Motorista. Quem guarda
// o papel ativo é o servidor (rota/nucleo/papel_ativo.py). A tela diz o dela em todo pedido, e ele recusa com 409 o da
// tela que ficou em outro: a outra aba trocou de papel. Com um papel só, ou com a chave do Desk desligada, nada muda.
import { useSyncExternalStore } from 'react';

export const CABECALHO = 'X-Rota-Papel';

const rota = () => ((globalThis as { rota?: { papel?: string | null } }).rota ??= {});
const ouvintes = new Set<() => void>();
let velha = false; // o servidor recusou esta tela

export const papelDaTela = () => rota().papel ?? undefined;

export function mudarPapel(papel?: string, ficouVelha = false) {
  if (papel === papelDaTela() && ficouVelha === velha) return;
  rota().papel = papel;
  velha = ficouVelha;
  ouvintes.forEach((avisar) => avisar());
}

const ouvir = (avisar: () => void) => {
  ouvintes.add(avisar);
  return () => void ouvintes.delete(avisar);
};
export const usePapel = () => useSyncExternalStore(ouvir, papelDaTela, papelDaTela);
export const useTelaVelha = () => useSyncExternalStore(ouvir, () => velha, () => velha);

/** O pedido com o papel da tela. O que foi guardado sem sinal leva o de quando foi feito (rascunho.ts). */
export async function noPapel(url: string, init: RequestInit, enviar: (url: string, init: RequestInit) => Promise<Response>) {
  const daTela = papelDaTela();
  const cabecalhos = { ...(daTela && { [CABECALHO]: daTela }), ...(init.headers as Record<string, string>) };
  const resposta = await enviar(url, { ...init, headers: cabecalhos });
  const enviado = cabecalhos[CABECALHO];
  // Só vale para a tela que não mudou de papel enquanto esperava a resposta.
  if (papelDaTela() !== daTela || enviado !== daTela) return resposta;
  const novo = resposta.headers?.get(CABECALHO);
  if (resposta.status === 409) mudarPapel(daTela, true);
  else if (resposta.ok && novo) mudarPapel(novo);
  return resposta;
}
