import { buscar, comCsrf } from './api';
import { apagarTudo } from './rascunho-guardado';

/** Sair (Frappe): a sessão acaba no servidor, e os rascunhos e os PDF guardados saem deste aparelho. */
export async function sairDoAparelho() {
  const resposta = await buscar('/api/method/logout', { method: 'POST', headers: comCsrf({ Accept: 'application/json' }) });
  if (!resposta.ok) throw new Error('Não deu para sair. Tente de novo.');
  await apagarTudo();
  globalThis.location.assign('/emissor/entrar'); // página nova: a sessão e o token do formulário mudaram
}
