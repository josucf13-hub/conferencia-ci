// As Notas que abrem sem internet no app instalado (história 102 da spec #51): a Nota lida, com o texto do QR, e os PDF
// dela, cifrados (cifrado.ts). Quem apaga é apagarNotas, no Sair, na conta excluída e quando a sessão acaba.
import { Directory, File } from 'expo-file-system';

import { buscar, chamar } from './api';
import { gravarCifrado, lerCifrado, NOTAS, pdfDe, VIAGEM, vigia } from './cifrado';
import { lerNota, type Nota } from './nota/comum';
import { aGuardar, emOrdem, percorrer, resumoDe, type Ficha } from './nota/copia';
import type { ResumoDaNota } from './pecas';
import { semSinal } from './rascunho';

// As viagens do motorista da frota ficam do mesmo jeito, cada uma numa pasta; a lista e a marca, na que não tem nome de Nota.
const daViagem = (nota: string, arquivo: string) => new File(NOTAS, VIAGEM + nota, arquivo);
export const soDirigia = () => daViagem('', 'so-dirige').exists;
export function marcarSoDirige(sim: boolean) {
  const marca = daViagem('', 'so-dirige');
  if (sim === marca.exists) return;
  if (!sim) return marca.delete();
  marca.parentDirectory.create({ idempotent: true, intermediates: true });
  marca.create();
}


const LIMITE = 30; // uma página da lista, como no navegador
type Guardada = Ficha & { nota: Nota };

const arquivoDe = (nome: string) => new File(NOTAS, nome, 'nota');

// A quebrada é como se não existisse: não derruba a tela, e a próxima leitura com internet a refaz.
const lerFicha = async (nome: string): Promise<Guardada | undefined> => {
  const arquivo = arquivoDe(nome);
  if (!arquivo.exists) return undefined;
  return lerCifrado(arquivo).then((claro) => JSON.parse(new TextDecoder().decode(claro)), () => undefined);
};

const todas = () => (NOTAS.exists ? NOTAS.list() : []) as Directory[];
const pastas = () => todas().filter((p) => !p.name.startsWith(VIAGEM));

/** Abre lugar para mais uma: sai a mais antiga, e antes dela a quebrada e a cancelada. Falso se a nova é a mais antiga. */
async function abrirLugar(nova: ResumoDaNota) {
  const todas = pastas();
  if (todas.length < LIMITE) return true;
  const fichas = await Promise.all(todas.map((p) => lerFicha(p.name)));
  const ordem = emOrdem([...fichas.flatMap((f) => f?.resumo ?? []), nova]).slice(0, LIMITE).map((n) => n.name);
  if (!ordem.includes(nova.name)) return false;
  for (const pasta of todas) if (!ordem.includes(pasta.name)) pasta.delete();
  return true;
}

// Uma de cada vez: a lista e a tela da Nota guardam juntas, e a leitura velha não pode terminar por cima da nova.
let fila: Promise<unknown> = Promise.resolve();
function guardar(nota: Nota, resumo: ResumoDaNota, vale: () => boolean) {
  const vez = fila.then(() => guardarUma(nota, resumo, vale));
  fila = vez.catch(() => undefined);
  return vez;
}

async function guardarUma(nota: Nota, resumo: ResumoDaNota, vale: () => boolean) {
  const antes = await lerFicha(nota.name);
  const quer = aGuardar(nota, antes);
  if (!quer || (!antes && !(await abrirLugar(resumo)))) return;
  const gravar = (marca: string) =>
    gravarCifrado(arquivoDe(nota.name), new TextEncoder().encode(JSON.stringify({ marca, resumo: { ...antes?.resumo, ...resumo }, nota })), vale);
  const emDia = antes?.marca === quer.marca && quer.pdfs.every((url) => pdfDe(url).exists);
  await gravar(emDia ? quer.marca : ''); // a Nota e o QR primeiro: se o sinal cair nos PDF, ela já abre
  if (emDia) return;
  // O PDF do documento que deixou de valer não abre mais, nem se o novo não chegar.
  const ficam = [arquivoDe(nota.name), ...quer.validos.map(pdfDe)].map((f) => f.name);
  if (vale()) for (const f of new Directory(NOTAS, nota.name).list()) if (!ficam.includes(f.name) && !f.name.startsWith('baixar_mdfe')) f.delete();
  for (const url of quer.pdfs) {
    const pdf = await buscar(url, { headers: { Accept: 'application/pdf, application/json' } });
    if (!pdf.ok || !vale()) return;
    await gravarCifrado(pdfDe(url), new Uint8Array(await pdf.arrayBuffer()), vale);
  }
  await gravar(quer.marca);
}

/** A Nota e os PDF dela ficam no aparelho. Os PDF só são pedidos de novo se um documento ou evento mudou. */
export const guardarNota = (nota: Nota, resumo: ResumoDaNota = resumoDe(nota)) => guardar(nota, resumo, vigia());

export async function guardarAutorizadas(notas: ResumoDaNota[]) {
  const vale = vigia();
  await percorrer(notas, lerFicha, async (n) => guardar(await lerNota(n.name), n, vale));
}

/** As Notas que abrem sem internet, da mais nova para a mais velha. */
export async function guardadas(): Promise<ResumoDaNota[]> {
  const fichas = await Promise.all(pastas().map((p) => lerFicha(p.name)));
  return emOrdem(fichas.flatMap((f) => f?.resumo ?? []));
}

/** Com a rede primeiro; sem sinal ou com o servidor fora do ar, a guardada (o mesmo de public/sw.js). */
export async function abrirNota(nome: string): Promise<Nota> {
  try {
    return await lerNota(nome);
  } catch (erro) {
    const copia = semSinal(erro) || (erro as { status?: number }).status! >= 500 ? await lerFicha(nome) : undefined;
    if (copia) return copia.nota;
    throw erro;
  }
}

export const urlDaViagem = (nota: string, tipo: string, chave: string) => `/api/method/rota.emissor.viagens.baixar?nota=${encodeURIComponent(nota)}&tipo=${encodeURIComponent(tipo)}&chave=${chave}`;

export type DaViagem = { tipo: string; situacao: string; chave: string };
export const pdfsDaViagem = (nota: string, documentos: DaViagem[]) =>
  documentos.filter((d) => d.situacao === 'Autorizado').map((d) => urlDaViagem(nota, d.tipo, d.chave));

/** A lista (sem `nota`) ou uma viagem: com a rede primeiro; sem sinal ou com o servidor fora do ar, a guardada. */
export async function lerViagem(nota = '') {
  const vale = vigia();
  const arquivo = daViagem(nota, 'lida');
  try {
    const lida = await chamar(nota ? `rota.emissor.viagens.ler?nota=${encodeURIComponent(nota)}` : 'rota.emissor.viagens.listar');
    await gravarCifrado(arquivo, new TextEncoder().encode(JSON.stringify(lida)), vale).catch(() => undefined); // sem espaço, abre assim mesmo
    return lida;
  } catch (erro) {
    if (arquivo.exists && (semSinal(erro) || (erro as { status?: number }).status! >= 500)) {
      const claro = await lerCifrado(arquivo).catch(() => undefined);
      if (claro) return JSON.parse(new TextDecoder().decode(claro));
    }
    throw erro;
  }
}

/** Cada PDF tem a chave do documento no endereço: o que já está aqui não muda. */
export async function guardarViagem(pdfs: string[]) {
  const vale = vigia();
  for (const url of pdfs.filter((u) => !pdfDe(u).exists)) {
    const pdf = await buscar(url, { headers: { Accept: 'application/pdf, application/json' } });
    if (!pdf.ok || !vale()) return;
    await gravarCifrado(pdfDe(url), new Uint8Array(await pdf.arrayBuffer()), vale);
  }
}

/** Só ficam no aparelho as viagens que a pessoa ainda vê: quem saiu da frota não guarda nenhuma. */
export async function esquecerViagens(ficam: string[]) {
  for (const pasta of todas().filter((p) => p.name.startsWith(VIAGEM))) {
    const nota = pasta.name.slice(VIAGEM.length);
    if (!(nota ? ficam.includes(nota) : ficam.length || soDirigia())) pasta.delete();
  }
}
