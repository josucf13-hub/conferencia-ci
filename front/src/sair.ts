import { buscar } from './api';
import { desligar } from './localizacao';
import { apagarTudo } from './rascunho-guardado';
import { encerrarSessao, irParaEntrar } from './servidor';

/** Sair (Frappe): a sessão acaba no servidor, e os rascunhos e os PDF guardados saem deste aparelho. */
export async function sairDoAparelho() {
  const resposta = await buscar('', undefined, encerrarSessao);
  if (!resposta.ok) throw new Error('Não deu para sair. Tente de novo.');
  await desligar().catch(() => {}); // para a localização no trajeto antes de apagar o que ela guardou
  await apagarTudo();
  irParaEntrar();
}
