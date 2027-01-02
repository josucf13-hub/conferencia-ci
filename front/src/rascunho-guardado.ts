// Rascunho sem sinal (#68, spec #51): a Nota montada sem rede fica no aparelho, cifrada, com um id gerado aqui.
// IndexedDB e WebCrypto direto, como o aparelho registrado (aparelho.ts): a primeira entrega é web (ADR 0003), e o
// expo-sqlite/kv-store na web pede wasm e os cabeçalhos COOP/COEP que o servidor do Frappe não manda.
// No app instalado, quem guarda é rascunho-guardado.native.ts (#99).
import { mudarPapel, papelDaTela } from './papel';

// corpo é o que sobe; formulario é o que a pessoa vê, com o que o corpo ainda não leva (o nome de quem está sem CNPJ).
import { FORMA_DO_INICIO, SO_DIRIGE } from './guardadas';

export type Rascunho = { id: string; corpo: Record<string, unknown>; formulario?: Record<string, unknown> };

const AES = { name: 'AES-GCM', length: 256 };

function pedido<T>(req: IDBRequest<T>) {
  return new Promise<T>((ok, falha) => {
    req.onsuccess = () => ok(req.result);
    req.onerror = () => falha(req.error);
  });
}

async function armazem(loja: 'notas' | 'chave', modo: IDBTransactionMode) {
  const abrir = indexedDB.open('rota-rascunhos', 1);
  abrir.onupgradeneeded = () => ['notas', 'chave'].forEach((l) => abrir.result.createObjectStore(l));
  return (await pedido(abrir)).transaction(loja, modo).objectStore(loja);
}

const temArmazem = () => typeof indexedDB !== 'undefined';

// A chave da cifra não sai do navegador (não exportável), como a do aparelho registrado.
async function chave() {
  const guardada = await pedido<CryptoKey | undefined>((await armazem('chave', 'readonly')).get('aes'));
  if (guardada) return guardada;
  const nova = await crypto.subtle.generateKey(AES, false, ['encrypt', 'decrypt']);
  await pedido((await armazem('chave', 'readwrite')).put(nova, 'aes'));
  return nova;
}

/** Vai junto o papel da tela (#122): sobe só com a pessoa nele. */
export async function guardar(id: string, corpo: Record<string, unknown>, formulario?: Record<string, unknown>) {
  if (!temArmazem()) return;
  await assumirAparelho();
  const iv = crypto.getRandomValues(new Uint8Array(12));
  const texto = JSON.stringify({ corpo: { papel: papelDaTela(), ...corpo }, formulario });
  const dados = await crypto.subtle.encrypt({ name: 'AES-GCM', iv }, await chave(), new TextEncoder().encode(texto));
  await pedido((await armazem('notas', 'readwrite')).put({ iv, dados }, id));
}

export async function listar(): Promise<Rascunho[]> {
  if (!temArmazem()) return [];
  await assumirAparelho();
  const loja = await armazem('notas', 'readonly');
  const [ids, valores] = await Promise.all([pedido(loja.getAllKeys()), pedido(loja.getAll())]);
  if (!ids.length) return [];
  const k = await chave();
  return Promise.all(
    ids.map(async (id, i) => {
      const claro = await crypto.subtle.decrypt({ name: 'AES-GCM', iv: valores[i].iv }, k, valores[i].dados);
      const lido = JSON.parse(new TextDecoder().decode(claro));
      return { id: String(id), ...(lido.corpo && !lido.metodo ? lido : { corpo: lido }) }; // antes, só o corpo era guardado
    }),
  );
}

export async function remover(id: string) {
  if (temArmazem()) await pedido((await armazem('notas', 'readwrite')).delete(id));
}

// Quem entrou neste aparelho, pelo usuário técnico do Frappe (cookie `user_id`, sem dado pessoal). Se não é quem usou
// por último (a sessão venceu sem Sair), o que ficou guardado sai: o rascunho de uma pessoa não pode subir na conta da
// outra. guardar e listar passam por aqui, então vale para qualquer caminho de entrada (app, Desk, link).
// Devolve se o aparelho era de outra pessoa, mesmo que outra tela já tenha feito a troca nesta página.
let trocou = false;
let assumindo: Promise<boolean> | undefined;
// Uma por vez: a segunda limpeza apagaria o que a pessoa nova acabou de guardar.
export const assumirAparelho = () => (assumindo ??= assumir().finally(() => (assumindo = undefined)));

async function assumir() {
  const dono = /(?:^|; )user_id=([^;]*)/.exec(globalThis.document?.cookie ?? '')?.[1];
  // Sessão vencida (Guest) não é outra pessoa: o rascunho espera o dono entrar de novo.
  if (!temArmazem() || !dono || dono === 'Guest') return trocou;
  const antes = await pedido<string | undefined>((await armazem('chave', 'readonly')).get('dono'));
  if (antes === dono) return trocou;
  await apagarTudo();
  await pedido((await armazem('chave', 'readwrite')).put(dono, 'dono'));
  return (trocou ||= antes !== undefined);
}

// Ao excluir a conta (#72) e no Sair: os rascunhos, a chave deles e as Notas e PDF que o service worker guardou
// (public/sw.js, cache rota-pdf-v1) saem do aparelho. O aviso impede que uma resposta a caminho volte para o cache.
export async function apagarTudo() {
  mudarPapel();
  globalThis.localStorage?.removeItem(SO_DIRIGE);
  globalThis.localStorage?.removeItem(FORMA_DO_INICIO);
  globalThis.navigator?.serviceWorker?.controller?.postMessage('apagar');
  if (typeof caches !== 'undefined') await caches.delete('rota-pdf-v1');
  if (!temArmazem()) return;
  await pedido((await armazem('notas', 'readwrite')).clear());
  await pedido((await armazem('chave', 'readwrite')).clear());
}
