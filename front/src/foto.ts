import * as DocumentPicker from 'expo-document-picker';

/** A foto tirada na hora (`camera`) ou escolhida no aparelho. undefined se a pessoa desistiu. */
export async function escolherFoto(camera = true): Promise<File | undefined> {
  // O seletor do Expo não sabe pedir a câmera: na web, o campo é nosso. No computador, `capture` não muda nada.
  if (typeof document === 'undefined') return (await DocumentPicker.getDocumentAsync({ type: 'image/*' })).assets?.[0]?.file;
  const campo = Object.assign(document.createElement('input'), { type: 'file', accept: 'image/*' });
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
