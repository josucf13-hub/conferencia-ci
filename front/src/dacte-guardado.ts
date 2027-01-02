// O DACTE do Motorista para a fiscalização (rota.frete.fiscalizacao). No app instalado, a cópia é baixada quando os
// documentos saem, fica cifrada na loja dos rascunhos e abre sem sinal. Sai do aparelho na entrega, no cancelamento, quando
// a pessoa deixa de dirigir a Viagem e quando a sessão acaba (servidor.native.ts). No navegador nada fica guardado.
import { Platform } from 'react-native';

import { chamar } from './api';
import { semSinal } from './rascunho';
import { guardar, listar, remover } from './rascunho-guardado';
import type { Viagem } from './viagem';

const ID = 'dacte'; // servidor.native.ts apaga por este nome
type Dacte = { dacte: string; paginas: string[] };
type Copia = Dacte & { copia: true; viagem: string };

const ler = async () => (await listar().catch(() => [])).find((r) => r.id === ID)?.corpo as Copia | undefined;
const baixar = (v: Viagem): Promise<Dacte> => chamar('rota.frete.fiscalizacao.dacte', { viagem: v.name });

let esperado: string | undefined; // o que pode ficar guardado agora: um download que termina tarde não volta com a cópia

/** Há cópia para conferir, ou a Viagem em que a pessoa dirige ainda pode ganhar uma? */
export const querDacte = async (v?: Viagem) => Platform.OS !== 'web' && (!!v?.so_dirijo || !!(await ler()));

export async function esquecerDacte() {
  esperado = undefined;
  await remover(ID).catch(() => {});
}

/** Guarda a cópia que falta ou apaga a que não vale mais. `aDeAgora`: `v` é a Viagem em que a pessoa está, ou nenhuma. */
export async function acertarDacte(v: Viagem | null, aDeAgora: boolean) {
  if (Platform.OS === 'web') return;
  const dacte = v?.so_dirijo && v.dirijo && v.situacao !== 'Entregue' ? v.nota?.dacte : undefined;
  const copia = await ler();
  if (dacte && copia?.dacte === dacte) return;
  if (copia && (aDeAgora || dacte || copia.viagem === v?.name)) await esquecerDacte();
  if (!dacte) return;
  esperado = dacte;
  void baixar(v!).then(async (novo) => {
    if (esperado === novo.dacte) await guardar(ID, { copia: true, viagem: v!.name, ...novo });
  }).catch(() => {}); // sem sinal, tenta de novo na próxima vez que a Viagem abrir
}

export async function paginasDoDacte(v: Viagem) {
  const copia = await ler();
  if (copia && copia.dacte === v.nota?.dacte) return copia.paginas;
  try {
    return (await baixar(v)).paginas;
  } catch (erro) {
    throw semSinal(erro) ? new Error('Sem sinal, e o DACTE ainda não está guardado neste aparelho. Abra de novo quando o sinal voltar.') : erro;
  }
}
