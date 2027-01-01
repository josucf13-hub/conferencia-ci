// A ligação com o servidor na web: mesma origem e cookie de sessão (ADR 0003). No app instalado, quem vale é o
// servidor.native.ts, com o endereço do servidor e o token do OAuth 2.

import { noPapel } from './papel';

// Token CSRF da sessão, que o servidor põe no index.html (rota/web.py). A sessão aberta pelo Desk exige ele em todo POST.
const comCsrf = (cabecalhos?: HeadersInit) => {
  const csrf = (globalThis as { rota?: { csrf?: string | null } }).rota?.csrf;
  return csrf ? { ...(cabecalhos as Record<string, string>), 'X-Frappe-CSRF-Token': csrf } : cabecalhos;
};

export const pedir = (url: string, init: RequestInit = {}) => noPapel(url, init, (u, i) => fetch(u, { ...i, headers: comCsrf(i.headers) }));

// Sair, em Eu: a sessão acaba no servidor, e a página é nova porque a sessão e o token do formulário mudaram.
export const encerrarSessao = () => pedir('/api/method/logout', { method: 'POST', headers: { Accept: 'application/json' } });
export const irParaEntrar = (busca = '') => globalThis.location.assign(`/emissor/entrar${busca}`);

// O instalador da Nota, só com a emissão, é do celular (servidor.native.ts).
export const SO_NOTA = false;

// Onde ficam as páginas públicas do servidor (/privacidade e /excluir-conta, rota/nucleo/paginas.py): na web, a mesma origem.
export const ORIGEM = '';

export const novoId = () => crypto.randomUUID();

// A web já chega com `globalThis.rota` no index.html; o app instalado pergunta ao servidor antes de abrir.
export const usePronto = () => true;

// Nestas telas é normal não haver sessão, e cada uma já trata a recusa: a abertura, a de entrar e a Nota preparada.
const SEM_LOGIN = /^\/emissor\/?(entrar|preparada)?\/?$/;

/** O servidor recusou porque a sessão deste navegador acabou. No app instalado, quem trata é a renovação do token. */
export function sessaoPerdida(resposta: Response) {
  if (!resposta.headers?.get('X-Rota-Sem-Sessao') || SEM_LOGIN.test(globalThis.location?.pathname ?? '')) return false;
  const { rota } = globalThis as { rota?: { csrf?: string | null } };
  if (rota) rota.csrf = null; // era da sessão que acabou
  return true;
}
