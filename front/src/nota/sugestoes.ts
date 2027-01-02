// O que a Nota já sabe ou a pessoa já usou, oferecido no campo vazio, com a origem escrita. Nada entra sozinho: frete, seguro e
// quem gerou o CIOT mudam imposto ou responsabilidade, então a pessoa lê, toca e ainda confere (rota/emissor/notas.py, recentes).
import { noCampo } from '../dinheiro';
import { cep, data, documento, real } from '../formatos';

type Texto = string | null;
type Parte = Record<string, Texto | undefined>;
export type Recente = Record<
  'veiculo' | 'motorista' | 'origem_municipio' | 'origem_uf' | 'destino_municipio' | 'destino_uf' | 'ciot_documento' | 'seguradora' | 'seguradora_cnpj' | 'apolice'
  | 'seguro_responsavel' | 'toma' | 'vale_pedagio_fornecedor' | 'tac_documento' | 'tac_email' | 'tac_celular', Texto
> & { creation: string; valor_frete: number; distancia_km: number; entregas: number; eixos: number; participantes: Parte[] };
export type Dica = { titulo: string; sub: string; campos: Record<string, string> };
type Tela = {
  campos: Record<string, string>; remetente: Parte; destinatario: Parte; tomador: Parte; subcontratado: boolean; paraTac: boolean;
  entregas: unknown[]; recentes: Recente[]; freteDaDanfe?: number;
};

const igual = (a?: Texto, b?: Texto) => !!a && !!b && a.trim().toLowerCase() === b.trim().toLowerCase();
const daParte = (r: Recente, papel: string) => r.participantes.find((p) => p.papel === papel);
const quemPagou = (r: Recente) => daParte(r, 'Tomador') ?? daParte(r, r.toma === '3' ? 'Destinatário' : 'Remetente');

/** Quem paga o frete, quando é um só. Na Nota preparada quem contrata o TAC é a Empresa, e não o tomador da carga. */
function quemPaga(f: Tela): Dica[] {
  if (f.paraTac || f.campos.tac_documento || f.entregas.length) return [];
  const p = f.subcontratado ? f.tomador : f.campos.toma === '3' ? f.destinatario : f.remetente;
  return p.documento && p.nome ? [{ titulo: `É quem paga o frete: ${p.nome}`, sub: documento(p.documento), campos: { valor: p.documento } }] : [];
}

export function dicas(campo: string, f: Tela): Dica[] {
  if (f.campos[campo]?.trim()) return [];
  const c = f.campos;
  const minhas = f.recentes.filter((r) => !!r.tac_documento === (f.paraTac || !!c.tac_documento));
  const naRota = f.entregas.length ? [] : minhas.filter((r) => !r.entregas && igual(r.origem_municipio, c.origem_municipio) && igual(r.origem_uf, c.origem_uf)
    && igual(r.destino_municipio, c.destino_municipio) && igual(r.destino_uf, c.destino_uf));
  const no = (valores: Dica[]) => valores.map((d) => ({ ...d, campos: { [campo]: d.campos.valor } }));
  // Os últimos valores diferentes deste campo.
  const usados = (chave: 'ciot_documento' | 'vale_pedagio_fornecedor' | 'tac_documento', quantos: number) =>
    minhas.filter((r, i) => r[chave] && minhas.findIndex((x) => x[chave] === r[chave]) === i).slice(0, quantos);

  if (campo === 'valor_frete') {
    const r = naRota.find((x) => x.valor_frete && igual(daParte(x, 'Remetente')?.documento, f.remetente.documento) && igual(daParte(x, 'Destinatário')?.documento, f.destinatario.documento));
    const daDanfe: Dica[] = f.freteDaDanfe && !f.entregas.length ? [{
      titulo: real(f.freteDaDanfe), sub: 'Veio da DANFE. É o frete cobrado na nota da carga: confira se é o que você recebe.', campos: { valor_frete: noCampo(f.freteDaDanfe) },
    }] : [];
    if (r?.valor_frete === f.freteDaDanfe) return daDanfe;
    return r ? [...daDanfe, { titulo: real(r.valor_frete), sub: `O frete da última viagem igual a esta, em ${data(r.creation)}`, campos: { valor_frete: noCampo(r.valor_frete) } }] : daDanfe;
  }
  if (campo === 'distancia_km') {
    const r = naRota.find((x) => x.distancia_km);
    return r ? [{ titulo: `${noCampo(r.distancia_km)} km`, sub: `A distância da última viagem nesta rota, em ${data(r.creation)}`, campos: { distancia_km: noCampo(r.distancia_km) } }] : [];
  }
  if (campo === 'cep_carga' || campo === 'cep_descarga') {
    const [p, cidade, de] = campo === 'cep_carga' ? [f.remetente, c.origem_municipio, 'remetente'] : [f.destinatario, c.destino_municipio, 'destinatário'];
    return p.cep && (!cidade || igual(p.municipio, cidade)) ? [{ titulo: cep(p.cep), sub: `CEP do ${de}`, campos: { [campo]: p.cep } }] : [];
  }
  if (campo === 'ciot_documento') {
    const paga = no(quemPaga(f));
    const quem = paga[0]?.campos[campo];
    // Quem gerou por último para este contratante; sem saber quem é, o último de todos.
    const antes = minhas.filter((r) => r.ciot_documento && r.ciot_documento !== quem && (!quem || igual(quemPagou(r)?.documento, quem)));
    return [...paga, ...antes.slice(0, 1).map((r) => ({ titulo: documento(r.ciot_documento), sub: `Quem gerou o CIOT da viagem de ${data(r.creation)}`, campos: { ciot_documento: r.ciot_documento! } }))];
  }
  if (campo === 'vale_pedagio_pagador' || (campo === 'seguro_documento' && c.seguro_responsavel === '2')) return no(quemPaga(f));
  if (campo === 'vale_pedagio_fornecedor') {
    return usados(campo, 2).map((r) => ({ titulo: documento(r[campo]), sub: `A fornecedora da viagem de ${data(r.creation)}`, campos: { [campo]: r[campo]! } }));
  }
  if (campo === 'seguradora_cnpj') {
    // A apólice é de quem fez o seguro: a de quem contratou só serve para o mesmo contratante.
    const paga = quemPaga(f)[0]?.campos.valor;
    const r = minhas.find((x) => x.seguradora_cnpj && x.apolice && x.seguro_responsavel === (c.seguro_responsavel ?? '1') && (x.seguro_responsavel === '1' || igual(quemPagou(x)?.documento, paga)));
    return r ? [{
      titulo: `${r.seguradora}, apólice ${r.apolice}`, sub: `O seguro da viagem de ${data(r.creation)}. Confira se ainda vale.`,
      campos: { seguradora: r.seguradora ?? '', seguradora_cnpj: r.seguradora_cnpj!, apolice: r.apolice! },
    }] : [];
  }
  if (campo === 'tac_documento') {
    return usados(campo, 3).map((r) => ({
      titulo: documento(r.tac_documento), sub: `Contratado na viagem de ${data(r.creation)}${r.tac_email ? `, ${r.tac_email}` : ''}`,
      campos: { tac_documento: r.tac_documento!, tac_email: r.tac_email ?? '', tac_celular: r.tac_celular ?? '' },
    }));
  }
  return [];
}

// categCombVeic do MDF-e: os eixos do caminhão com os reboques.
const DOS_EIXOS = ['02', '04', '06', '07', '08', '10', '11', '12', '13'];
/** A categoria do vale-pedágio pelos eixos do conjunto da última viagem, do mesmo caminhão quando já foi escolhido. */
export function categoria(f: Tela): string | undefined {
  const r = f.recentes.find((x) => x.eixos > 1 && !!x.tac_documento === f.paraTac && (!f.campos.veiculo || x.veiculo === f.campos.veiculo));
  return r && (DOS_EIXOS[r.eixos - 2] ?? '14');
}

/** Até 3 clientes já usados neste papel, do mais novo para o mais velho. Com o documento já lido, só ele, se tiver o que falta. */
export function clientes(recentes: Recente[], papel: string, valor: Parte = {}, faltam: string[] = []): Parte[] {
  const serve = (p: Parte) => (valor.documento ? p.documento === valor.documento && faltam.some((c) => !valor[c] && p[c]) : !valor.nome);
  const todos = recentes.flatMap((r) => r.participantes).filter((p) => p.papel === papel && p.documento && p.nome && serve(p));
  return todos.filter((p, i) => todos.findIndex((x) => x.documento === p.documento) === i).slice(0, 3).map(({ papel: _, ...p }) => p);
}
