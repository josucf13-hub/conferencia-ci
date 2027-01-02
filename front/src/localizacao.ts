// A localização no trajeto (#103) só existe no app instalado do Frete (localizacao.native.ts). O navegador não segue a
// posição com a tela apagada: aqui nada liga, e a tela diz isso.
import type { Viagem } from './viagem';

export const TEM = false;
export const ligada = async () => false;
export const mudouOTexto = async (_empregado = false) => false;
export async function ligar(_empregado: boolean) {}
export async function desligar() {}
export async function acertar(_viagem: Viagem | null, _corrente: boolean) {}
export async function enviarPontos() {}
