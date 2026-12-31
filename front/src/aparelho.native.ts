// Aparelho registrado (#63) no app instalado (#99): o mesmo par ECDSA P-256 e a mesma assinatura da web (r e s de
// 32 bytes sobre SHA-256), que o servidor já confere. A chave privada fica no cofre do sistema.
// shortcut: a privada passa pela memória do app ao assinar; quando houver Xcode e Android SDK para compilar um
// módulo próprio, gerar e assinar dentro do Keystore e do Secure Enclave.
import { p256 } from '@noble/curves/nist.js';
import { getRandomBytes } from 'expo-crypto';

import { chamar } from './api';
import { gravar, ler } from './cofre';

// Cabeçalho SPKI de uma chave P-256 sem compressão (RFC 5480); depois dele vem o ponto de 65 bytes.
const SPKI = '3059301306072a8648ce3d020106082a8648ce3d030107034200';

const deHex = (hex: string) => Uint8Array.from(hex.match(/../g) ?? [], (par) => parseInt(par, 16));
const paraHex = (bytes: Uint8Array) => Array.from(bytes, (b) => b.toString(16).padStart(2, '0')).join('');
const base64 = (bytes: Uint8Array) => btoa(String.fromCharCode(...bytes));

async function privada(criar: boolean) {
  const guardada = await ler('aparelho');
  if (guardada || !criar) return guardada ? deHex(guardada) : undefined;
  const nova = p256.utils.randomSecretKey(getRandomBytes(48));
  await gravar('aparelho', paraHex(nova));
  return nova;
}

// SPKI em base64. Com `criar`, gera o par se este aparelho ainda não tiver.
export async function chavePublica(criar = false) {
  const chave = await privada(criar);
  return chave && base64(new Uint8Array([...deHex(SPKI), ...p256.getPublicKey(chave, false)]));
}

// Cabeçalho para a ação que exige o aparelho. Sem chave guardada vai vazio, e o servidor responde "só lê".
export async function assinatura(acao: string, referencia: string): Promise<Record<string, string>> {
  const chave = await privada(false);
  if (!chave) return {};
  const { desafio } = await chamar('rota.nucleo.aparelho.desafio', {});
  const assinada = p256.sign(new TextEncoder().encode(`${desafio}\n${acao}\n${referencia}`), chave);
  return { 'X-Rota-Aparelho': `${desafio}.${base64(assinada)}` };
}
