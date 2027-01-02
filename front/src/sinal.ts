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
let saiu = false; // o servidor disse que a sessão deste aparelho acabou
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

/** A sessão acabou (false) ou a pessoa entrou de novo (true): aí as telas buscam tudo outra vez. */
export function marcarSessao(tem: boolean) {
  if (saiu === !tem) return;
  saiu = !tem;
  if (tem) refazer();
  else ouvintes.forEach((ouvinte) => ouvinte()); // o que já está na tela fica
}
const quando = (chegou: () => boolean) =>
  new Promise<void>((pronto) => {
    if (chegou()) return pronto();
    const parar = ouvir(() => {
      if (!chegou()) return;
      parar();
      pronto();
    });
  });
/** Espera a pessoa entrar de novo. Se o sinal cair antes, também volta: quem pediu trata a falta de sinal. */
export const sessaoDeVolta = () => quando(() => !saiu || caiu);
/** Para a ação que pergunta algo antes: ela não pode ficar esperando o login. */
export const sessaoAcabou = () => quando(() => saiu);

aoMudarARede(marcarSinal);

const pedidos = new Set<() => void>();
/** A pessoa tocou em Tentar de novo: as telas buscam, as que seguem a `vez` e as que esperam a volta da rede. */
export function tentarDeNovo() {
  refazer();
  pedidos.forEach((f) => f());
}

/** Chama `f` quando o aparelho volta a ter rede, ou quando a pessoa pede de novo; devolve como parar. */
export const aoVoltarOSinal = (f: () => void) => {
  const parar = aoMudarARede((tem) => tem && f());
  pedidos.add(f);
  return () => (pedidos.delete(f), parar());
};

export const useSemSinal = () => useSyncExternalStore(ouvir, () => caiu, () => false);
export const useSaiu = () => useSyncExternalStore(ouvir, () => saiu, () => false);
/** Muda quando é hora de buscar de novo. */
export const useVez = () => useSyncExternalStore(ouvir, () => vez, () => 0);
