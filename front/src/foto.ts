import * as DocumentPicker from 'expo-document-picker';

/** A foto tirada na hora (`camera`) ou escolhida no aparelho. undefined se a pessoa desistiu. */
export async function escolherFoto(camera = true, tipos = 'image/*'): Promise<File | undefined> {
  // O seletor do Expo não sabe pedir a câmera: na web, o campo é nosso. No computador, `capture` não muda nada.
  if (typeof document === 'undefined') return (await DocumentPicker.getDocumentAsync({ type: tipos.split(',') })).assets?.[0]?.file;
  const campo = Object.assign(document.createElement('input'), { type: 'file', accept: tipos });
  if (camera) campo.setAttribute('capture', 'environment');
  campo.style.display = 'none';
  document.body.appendChild(campo); // fora da página, o iPhone pode não avisar que a foto chegou
  const foto = await new Promise<File | undefined>((pronto) => {
    campo.addEventListener('change', () => pronto(campo.files?.[0]));
    campo.addEventListener('cancel', () => pronto(undefined));
    campo.click();
  });
  campo.remove();
  return foto;
}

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
