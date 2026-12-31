// O que cada Frete pede de quem está olhando, e a tela em que se resolve: vem primeiro no Início e em Meus Fretes.
// Só lê o que o servidor já manda.
import type { Href } from 'expo-router';

import { falta } from './ciot';
import { quando, type FreteFechado } from './frete';

export function oQuePede(f: FreteFechado): { texto: string; destino: Href } | undefined {
  // A Carga abre para a Empresa dona e para quem tem nela um Frete ou convite de pé (rota/frete/carga.py, pode); o externo não tem Carga.
  const carga: Href = f.carga ? { pathname: '/frete/carga', params: { c: f.carga } } : { pathname: '/frete/externo', params: { f: f.name } };
  const aqui: Href = '/frete/fretes'; // o CIOT que sobrou e a Nota da Estadia se resolvem em Meus Fretes
  if (f.situacao === 'Convidado') return f.lado === 'Contratado' && f.convite_vence_em ? { texto: `Responda ao convite até ${quando(f.convite_vence_em)}.`, destino: carga } : undefined;
  if (['Contratado', 'Em execução'].includes(f.situacao) && f.faltam.length) return { texto: falta(f.faltam), destino: carga };
  if (['Contratado', 'Em execução'].includes(f.situacao) && f.lado === 'Contratado' && f.viagem === 'A atribuir' && !f.repasse?.carga) return { texto: 'Escolha quem dirige.', destino: { pathname: '/frete/atribuir', params: { f: f.name } } };
  // O repasse publicado sem TAC também é com ela: escolher o candidato, convidar ou acertar o valor da Carga pausada.
  if (['Contratado', 'Em execução'].includes(f.situacao) && f.lado === 'Contratado' && f.viagem === 'A atribuir' && f.repasse?.carga) return { texto: 'Nenhum TAC fechou o repasse ainda.', destino: { pathname: '/frete/carga', params: { c: f.repasse.carga } } };
  if (f.situacao === 'Cancelamento pendente') return { texto: 'O cancelamento ainda não terminou.', destino: { pathname: '/frete/cancelar', params: { f: f.name } } };
  if (f.a_cancelar?.some((c) => !c.referencia)) return { texto: 'Falta cancelar o CIOT.', destino: aqui };
  if (f.a_encerrar.some((c) => !c.pendente)) return { texto: 'Falta encerrar o CIOT.', destino: aqui }; // o já pedido à ANTT só espera a resposta
  if (f.estadias_a_emitir?.length) return { texto: 'Falta emitir a Estadia.', destino: aqui };
  return undefined;
}

export const terminou = (f: FreteFechado) => ['Concluído', 'Cancelado'].includes(f.situacao);
