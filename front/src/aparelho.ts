// Aparelho registrado (#63): um par ECDSA P-256 do WebCrypto, com a chave privada não exportável, guardado no
// IndexedDB deste navegador. Só a chave pública sai daqui (no envio do certificado); cada ação que exige o
// aparelho leva um desafio do servidor assinado com a privada (rota/nucleo/aparelho.py).
import { chamar } from './api';

const ALGORITMO = { name: 'ECDSA', namedCurve: 'P-256' };

function pedido<T>(req: IDBRequest<T>) {
  return new Promise<T>((ok, falha) => {
    req.onsuccess = () => ok(req.result);
    req.onerror = () => falha(req.error);
  });
}

async function chaves(modo: IDBTransactionMode) {
  const abrir = indexedDB.open('rota-aparelho', 1);
  abrir.onupgradeneeded = () => abrir.result.createObjectStore('chaves');
  return (await pedido(abrir)).transaction('chaves', modo).objectStore('chaves');
}

async function par(criar: boolean): Promise<CryptoKeyPair | undefined> {
  if (typeof indexedDB === 'undefined') return undefined; // sem IndexedDB só lê; o app instalado usa aparelho.native.ts
  const guardado = await pedido<CryptoKeyPair | undefined>((await chaves('readonly')).get('par'));
  if (guardado || !criar) return guardado;
  const novo = (await crypto.subtle.generateKey(ALGORITMO, false, ['sign', 'verify'])) as CryptoKeyPair;
  await pedido((await chaves('readwrite')).put(novo, 'par'));
  return novo;
}

const base64 = (bytes: ArrayBuffer) => btoa(String.fromCharCode(...new Uint8Array(bytes)));

// SPKI em base64. Com `criar`, gera o par se este navegador ainda não tiver.
export async function chavePublica(criar = false) {
  const p = await par(criar);
  return p && base64(await crypto.subtle.exportKey('spki', p.publicKey));
}

// Cabeçalho para a ação que exige o aparelho. Sem par guardado vai vazio, e o servidor responde "só lê".
export async function assinatura(acao: string, referencia: string): Promise<Record<string, string>> {
  const p = await par(false);
  if (!p) return {};
  const { desafio } = await chamar('rota.nucleo.aparelho.desafio', {});
  const texto = new TextEncoder().encode(`${desafio}\n${acao}\n${referencia}`);
  const assinada = await crypto.subtle.sign({ name: 'ECDSA', hash: 'SHA-256' }, p.privateKey, texto);
  return { 'X-Rota-Aparelho': `${desafio}.${base64(assinada)}` };
}
