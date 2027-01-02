// A linha Plano de Início e de Eu, pela resposta de rota.nucleo.plano.meu_plano: a mesma regra nas duas telas.
import { data, type Tom } from './pecas';

export type Plano = { mostrar: boolean; ligada?: boolean; situacao?: string; teste_ate?: string; bloqueio?: string | null; atrasado_desde?: string | null };

export function linhaDoPlano(p: Plano): { titulo: string; sub: string; tom: Tom } {
  if (p.atrasado_desde) return { titulo: 'Plano atrasado', sub: `Venceu em ${data(p.atrasado_desde)}`, tom: 'erro' };
  if (p.situacao === 'Em teste')
    return p.bloqueio
      ? { titulo: 'Teste grátis', sub: `Acabou em ${data(p.teste_ate!)}`, tom: 'aviso' }
      : { titulo: 'Teste grátis', sub: `Até ${data(p.teste_ate!)}. Nada é cobrado antes.`, tom: 'info' };
  if (p.situacao !== 'Assinada') return { titulo: 'Plano', sub: 'Cancelado', tom: 'neutro' };
  return p.bloqueio ? { titulo: 'Plano', sub: 'Falta pagar', tom: 'aviso' } : { titulo: 'Plano', sub: 'Assinado', tom: 'ok' };
}
