// O arquivo que a pessoa escolhe (certificado, chaves do PES, PDF, XML) e a foto da DANFE. No app instalado:
// arquivo.native.ts.
import * as DocumentPicker from 'expo-document-picker';

export async function escolherArquivo(type?: string | string[]) {
  const arquivo = (await DocumentPicker.getDocumentAsync({ ...(type ? { type } : {}), base64: true })).assets?.[0];
  return arquivo?.base64 ? { nome: arquivo.name, base64: arquivo.base64, arquivo: arquivo.file } : undefined;
}

// `uri` só no app instalado: é por ela que o celular lê a foto (leitor-danfe.native.ts).
export type Foto = { tipo: string; corpo: BodyInit; uri?: string };

/** A foto tirada na hora (`camera`) ou escolhida no aparelho. undefined se a pessoa desistiu. */
export async function escolherFoto(_manter = false, camera = true, tipos = 'image/*'): Promise<Foto | undefined> {
  // O seletor do Expo não sabe pedir a câmera: na web, o campo é nosso. No computador, `capture` não muda nada.
  if (typeof document === 'undefined') {
    const escolhida = (await DocumentPicker.getDocumentAsync({ type: tipos.split(',') })).assets?.[0];
    return escolhida?.file && { tipo: escolhida.mimeType || escolhida.file.type, corpo: escolhida.file };
  }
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
  return foto && { tipo: foto.type, corpo: foto };
}

/** O navegador não deixa cópia do que a pessoa escolheu. */
export const esquecerEscolhidos = () => {};
