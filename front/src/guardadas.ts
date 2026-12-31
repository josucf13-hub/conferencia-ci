// As Notas que abrem sem internet neste aparelho (história 102 da spec #51). Ao autorizar, o app pede sozinho a Nota
// e os PDF dela, e o service worker (public/sw.js) guarda a cópia. Aqui fica só a ficha de cada uma, para listar.
// No app instalado: guardadas.native.ts.
import { prontos } from './compartilhar';
import { lerNota, urlDaNota, type Nota } from './nota/comum';
import { aGuardar, emOrdem, percorrer, resumoDe, type Ficha } from './nota/copia';
import type { ResumoDaNota } from './pecas';

const CACHE = 'rota-pdf-v1'; // o mesmo de public/sw.js; apagarTudo (rascunho-guardado.ts) apaga
const ficha = (nome: string) => `/emissor/guardada/${encodeURIComponent(nome)}`;

const temCache = () => typeof caches !== 'undefined' && Boolean(globalThis.navigator?.serviceWorker);

// Sem o service worker no comando desta página, o pedido passaria sem deixar cópia.
async function noComando() {
  const sw = navigator.serviceWorker;
  if (sw.controller) return true;
  return new Promise<boolean>((ok) => {
    sw.addEventListener('controllerchange', () => ok(true), { once: true });
    setTimeout(() => ok(Boolean(sw.controller)), 10_000);
  });
}

const lerFicha = async (nome: string): Promise<Ficha | undefined> => (await (await caches.open(CACHE)).match(ficha(nome)))?.json();
const porFicha = async (f: Ficha) => (await caches.open(CACHE)).put(ficha(f.resumo.name), new Response(JSON.stringify(f)));

/** A Nota e os PDF dela ficam no aparelho. Os PDF só são pedidos de novo se um documento ou evento mudou. */
export async function guardarNota(nota: Nota, resumo: ResumoDaNota = resumoDe(nota)) {
  if (!temCache()) return;
  // Até conferir, nenhuma cópia desta Nota vale para compartilhar: a cancelada não pode sair com o PDF de antes.
  for (const url of prontos) if (url.includes(`nota=${encodeURIComponent(nota.name)}&`)) prontos.delete(url);
  const antes = await lerFicha(nota.name);
  const quer = aGuardar(nota, antes);
  if (!quer || !(await noComando())) return;
  if (antes?.marca !== quer.marca) {
    await lerNota(nota.name); // a que chegou pode ter vindo antes do service worker
    for (const url of quer.pdfs) {
      const pdf = await fetch(url);
      if (!pdf.ok) return;
      await pdf.blob();
    }
  }
  await porFicha({ marca: quer.marca, resumo: { ...antes?.resumo, ...resumo } });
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
