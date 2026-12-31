// Se o servidor responde, visto pelos próprios pedidos do app: o navigator.onLine diz que há rede mesmo na estrada,
// com o celular ligado a uma antena que não entrega nada.
import { useSyncExternalStore } from 'react';

import { aoMudarARede } from './rede';

let caiu = globalThis.navigator?.onLine === false;
let vez = 0;
// Com sinal ruim, umas respostas chegam e outras não: a volta do sinal só refaz os pedidos uma vez a cada 10 segundos.
const PAUSA = 10_000;
let ultimaVolta = -PAUSA;
let relogio: ReturnType<typeof setTimeout> | undefined;
const ouvintes = new Set<() => void>();
const ouvir = (ouvinte: () => void) => (ouvintes.add(ouvinte), () => void ouvintes.delete(ouvinte));

/** Manda as telas buscarem de novo: o sinal voltou ou mudou o que está guardado no aparelho. */
export function refazer() {
  vez++;
  ouvintes.forEach((ouvinte) => ouvinte());
}

export function marcarSinal(tem: boolean) {
  if (caiu === !tem) return;
  caiu = !tem;
  ouvintes.forEach((ouvinte) => ouvinte());
  clearTimeout(relogio);
  if (!tem) return;
  const falta = ultimaVolta + PAUSA - Date.now();
  if (falta <= 0) voltou();
  else relogio = setTimeout(voltou, falta);
}

function voltou() {
  ultimaVolta = Date.now();
  refazer();
}

aoMudarARede(marcarSinal);

/** Chama `f` quando o aparelho volta a ter rede; devolve como parar. */
export const aoVoltarOSinal = (f: () => void) => aoMudarARede((tem) => tem && f());

export const useSemSinal = () => useSyncExternalStore(ouvir, () => caiu, () => false);
/** Muda quando é hora de buscar de novo. */
export const useVez = () => useSyncExternalStore(ouvir, () => vez, () => 0);
