// As Notas que abrem sem internet neste aparelho (história 102 da spec #51). Ao autorizar, o app pede sozinho a Nota
// e os PDF dela e guarda a cópia; quem a entrega sem internet é o service worker (public/sw.js). A ficha de cada uma,
// para listar, é a última a entrar: se a página fecha no meio, a próxima leitura da lista guarda de novo.
// No app instalado: guardadas.native.ts.
import { prontos } from './compartilhar';
import { lerNota, urlDaNota, type Nota } from './nota/comum';
import { aGuardar, emOrdem, percorrer, resumoDe, type Ficha } from './nota/copia';
import type { ResumoDaNota } from './pecas';

const CACHE = 'rota-pdf-v1'; // o mesmo de public/sw.js; apagarTudo (rascunho-guardado.ts) apaga
const ficha = (nome: string) => `/emissor/guardada/${encodeURIComponent(nome)}`;

const temCache = () => typeof caches !== 'undefined' && Boolean(globalThis.navigator?.serviceWorker);

const lerFicha = async (nome: string): Promise<Ficha | undefined> => (await (await caches.open(CACHE)).match(ficha(nome)))?.json();
const emJson = (dado: unknown) => new Response(JSON.stringify(dado));

/** A Nota e os PDF dela ficam no aparelho. Os PDF só são pedidos de novo se um documento ou evento mudou. */
export async function guardarNota(nota: Nota, resumo: ResumoDaNota = resumoDe(nota)) {
  if (!temCache()) return;
  // Até conferir, nenhuma cópia desta Nota vale para compartilhar: a cancelada não pode sair com o PDF de antes.
  for (const url of prontos) if (url.includes(`nota=${encodeURIComponent(nota.name)}&`)) prontos.delete(url);
  // Aberto uma vez só: se a pessoa sai no meio (apagarTudo), o que ainda chegar cai no cache apagado, que ninguém lê.
  const cache = await caches.open(CACHE);
  const antes = await lerFicha(nota.name);
  const quer = aGuardar(nota, antes);
  if (!quer) return;
  if (antes?.marca !== quer.marca) {
    const lida = await lerNota(nota.name);
    // A mesma regra de public/sw.js: sem documento autorizado, a leitura (o QR sai dela) não fica.
    if (lida.documentos.some((d) => d.situacao === 'Autorizado' || d.situacao === 'Encerrado')) await cache.put(urlDaNota(nota.name), emJson({ message: lida }));
    else await cache.delete(urlDaNota(nota.name));
    for (const url of quer.pdfs) {
      const pdf = await fetch(url);
      if (!pdf.ok) return;
      await cache.put(url, pdf);
    }
  }
  await cache.put(ficha(nota.name), emJson({ marca: quer.marca, resumo: { ...antes?.resumo, ...resumo } } satisfies Ficha));
  quer.pdfs.forEach((url) => prontos.add(url));
}

/** shortcut: só as da página lida (30); com frota maior, guardar por veículo. */
export async function guardarAutorizadas(notas: ResumoDaNota[]) {
  if (temCache()) await percorrer(notas, lerFicha, async (n) => guardarNota(await lerNota(n.name), n));
}

/** As Notas que abrem sem internet, da mais nova para a mais velha. */
export async function guardadas(): Promise<ResumoDaNota[]> {
  if (!temCache()) return [];
  const cache = await caches.open(CACHE);
  const chaves = (await cache.keys()).filter((p) => p.url.includes('/emissor/guardada/'));
  const fichas = await Promise.all(chaves.map(async (p) => {
    const { resumo } = (await (await cache.match(p))!.json()) as Ficha;
    if (resumo.criada) return resumo;
    // Ficha antiga, sem data nem valor: eles saem da Nota lida que está guardada junto.
    const lida = await cache.match(urlDaNota(resumo.name), { ignoreVary: true });
    return lida ? { ...resumoDe((await lida.json()).message), ...resumo } : resumo;
  }));
  return emOrdem(fichas);
}

/** Sem sinal, quem responde com a guardada é o service worker. */
export const abrirNota = lerNota;
