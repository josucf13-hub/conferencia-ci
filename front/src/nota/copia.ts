// O que da Nota fica no aparelho para abrir sem internet e quando se refaz (história 102 da spec #51): a mesma regra no
// navegador (guardadas.ts) e no app instalado (guardadas.native.ts).
import type { ResumoDaNota } from '../pecas';
import { nomesDe, urlDe, type Nota } from './comum';

export type Ficha = { marca: string; resumo: ResumoDaNota };

// Os mesmos dados da linha da lista (resumo, em rota/emissor/notas.py).
export const resumoDe = (n: Nota): ResumoDaNota => ({
  name: n.name,
  situacao: n.situacao,
  origem_municipio: (n.origem_municipio as string) ?? null,
  destino_municipio: (n.destino_municipio as string) ?? null,
  criada: n.creation as string,
  valor_frete: n.valor_frete as number,
  placa: n.placa ?? undefined,
  remetente: nomesDe(n, 'Remetente')[0] || null,
  documentos: n.documentos,
});

/** O endereço do PDF; com dois do mesmo tipo (coletas em etapas, #57), a chave diz qual. */
export const urlDoPdf = (nota: string, d: { tipo: string; chave?: string | null }, docs: { tipo: string }[]) =>
  urlDe(nota, d.tipo, undefined, (docs.filter((x) => x.tipo === d.tipo).length > 1 && d.chave) || undefined);

/** Os PDF que a cópia precisa ter, e a marca que muda quando eles mudam. Nada se a Nota não fica no aparelho. */
export function aGuardar(nota: Nota, antes?: Ficha) {
  const docs = nota.documentos.filter((d) => d.situacao === 'Autorizado');
  // Sem documento valendo, só quem já estava guardada muda: a encerrada não pode continuar "Autorizada" na lista.
  if (!antes && !docs.length) return undefined;
  // O arquivo ainda não chegou da Sefin: o PDF seria recusado. A próxima abertura tenta de novo.
  if (docs.some((d) => d.pdf_pronto === false)) return undefined;
  const validos = docs.map((d) => urlDoPdf(nota.name, d, docs));
  // A NFS-e cancelada troca o PDF guardado pelo que sai com a marca CANCELADA; com outra valendo, o servidor só dá a outra.
  if (antes && !docs.some((d) => d.tipo === 'NFS-e')) docs.push(...nota.documentos.filter((d) => d.tipo === 'NFS-e' && d.situacao === 'Cancelado'));
  return { validos, pdfs: docs.map((d) => urlDoPdf(nota.name, d, docs)), marca: JSON.stringify([docs.map((d) => d.chave), nota.eventos?.length ?? 0]) };
}

let guardando = false;
/** As autorizadas da lista, também as emitidas em outro aparelho, e as guardadas que mudaram de situação. */
export async function percorrer(notas: ResumoDaNota[], ler: (nome: string) => Promise<Ficha | undefined>, guardar: (n: ResumoDaNota) => Promise<void>) {
  if (guardando) return;
  guardando = true;
  try {
    for (const n of notas) {
      const antes = await ler(n.name);
      if (n.situacao === 'Autorizada' || (antes && antes.resumo.situacao !== n.situacao)) await guardar(n);
    }
  } finally {
    guardando = false;
  }
}

/** As que valem, da mais nova para a mais velha. */
export const emOrdem = (resumos: ResumoDaNota[]) =>
  resumos.filter((n) => n.situacao !== 'Cancelada').sort((a, b) => (b.criada ?? '').localeCompare(a.criada ?? ''));
