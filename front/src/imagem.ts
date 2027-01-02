// A imagem no canvas do navegador: reduzir a foto e medir se ela saiu tremida. Só na web: o app instalado lê a foto
// no próprio celular (imagem.native.ts).
import { lerImagem } from './leitor';

/** A imagem num canvas, com o lado `medida` (o maior, ou o menor) até `lado`. Sai em pé e sem o lugar onde foi tirada. */
export async function desenhar(foto: Blob | HTMLCanvasElement, lado: number, medida: 'max' | 'min' = 'max') {
  const original = foto instanceof Blob ? await createImageBitmap(foto) : foto;
  const escala = Math.min(1, lado / Math[medida](original.width, original.height));
  const tela = document.createElement('canvas');
  [tela.width, tela.height] = [original.width * escala, original.height * escala];
  const pincel = tela.getContext('2d', { willReadFrequently: true })!;
  pincel.imageSmoothingQuality = 'high';
  pincel.drawImage(original, 0, 0, tela.width, tela.height);
  return tela;
}

/** Os tons de cinza do canvas, um byte por pixel. */
export function emCinza(tela: HTMLCanvasElement) {
  const { data } = tela.getContext('2d')!.getImageData(0, 0, tela.width, tela.height);
  const cinza = new Uint8ClampedArray(tela.width * tela.height);
  for (let i = 0; i < cinza.length; i++) cinza[i] = data[i * 4] * 0.299 + data[i * 4 + 1] * 0.587 + data[i * 4 + 2] * 0.114;
  return cinza;
}

export const LADO_DA_NITIDEZ = 1400; // o lado menor da folha, para a medida valer em qualquer câmera
// shortcut: medido no Chrome 156 em 48 fotos fictícias (tremidas de 394 a 497, as outras de 568 para cima); refazer
// com fotos de celulares de verdade.
export const TREMIDA = 530;

/** Quanto as bordas saltam (variância do laplaciano). Baixo é foto tremida ou fora de foco. */
export function nitidez(cinza: Uint8ClampedArray, largura: number, altura: number) {
  let soma = 0, quadrados = 0, n = 0;
  for (let y = 1; y < altura - 1; y++) {
    for (let i = y * largura + 1; i < (y + 1) * largura - 1; i++) {
      const v = cinza[i - 1] + cinza[i + 1] + cinza[i - largura] + cinza[i + largura] - 4 * cinza[i];
      soma += v;
      quadrados += v * v;
      n++;
    }
  }
  return n ? quadrados / n - (soma / n) ** 2 : 0;
}

const LADO_DA_FOTO = 4000; // 12 MP, o que a câmera do celular tira
const MAIOR_FOTO = 8 * 1024 * 1024; // o que o leitor da Oracle aceita por arquivo
let avisouTremida = false;

/** A foto pronta para subir, em JPEG e no tamanho que o leitor aceita, e a chave do código de barras impresso, se deu
 *  para ler. A tremida volta um aviso uma vez; a seguinte passa, porque a pessoa já tentou. */
export async function prepararFoto(foto: Blob): Promise<{ corpo: Blob; chave?: string }> {
  if (typeof createImageBitmap !== 'function') return { corpo: foto };
  const tela = await desenhar(foto, LADO_DA_FOTO).catch(() => undefined);
  if (!tela) return { corpo: foto }; // o navegador não abre este formato: o servidor diz quais aceita
  const menor = await desenhar(tela, LADO_DA_NITIDEZ, 'min');
  avisouTremida = !avisouTremida && nitidez(emCinza(menor), menor.width, menor.height) < TREMIDA;
  if (avisouTremida) throw new Error('A foto saiu tremida. Apoie o celular e tire outra. Se sair igual, o app lê assim mesmo.');
  const chave = lerImagem(emCinza(tela), tela.width, tela.height);
  let pronta: Blob | null = null;
  for (const qualidade of [0.9, 0.7, 0.5]) {
    pronta = await new Promise((pronto) => tela.toBlob(pronto, 'image/jpeg', qualidade));
    if (pronta && pronta.size <= MAIOR_FOTO) break;
  }
  return { corpo: pronta ?? foto, chave: chave && !chave.erro ? chave.chave : undefined };
}
