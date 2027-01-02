// O arquivo que a pessoa escolhe e a foto da DANFE, no app instalado (#99).
import * as DocumentPicker from 'expo-document-picker';
import { File } from 'expo-file-system';
import * as ImagePicker from 'expo-image-picker';
import { Platform } from 'react-native';

import type { Foto } from './arquivo';
import { esquecerCopia, esquecerEscolhidos } from './cifrado';

export { esquecerEscolhidos };

export async function escolherArquivo(type?: string | string[]) {
  // O iPhone já entrega uma cópia (`asCopy: true`, em DocumentPickerModule.swift): outra, no cache, deixaria a primeira para
  // trás. O Android entrega o original, e a cópia no cache é a que o app lê e apaga.
  const iphone = Platform.OS === 'ios';
  let escolhido: DocumentPicker.DocumentPickerAsset | undefined;
  try {
    escolhido = (await DocumentPicker.getDocumentAsync({ ...(type ? { type } : {}), copyToCacheDirectory: !iphone })).assets?.[0];
    return escolhido && { nome: escolhido.name, base64: await new File(escolhido.uri).base64() };
  } finally {
    // O certificado e as chaves não ficam no aparelho.
    if (iphone && escolhido) esquecerCopia(escolhido.uri);
    esquecerEscolhidos();
  }
}

// Da galeria. Com `quality` menor que 1 o iPhone converte a foto HEIC em JPEG, que o OCR lê.
/** `manter`: a cópia fica até quem pediu esquecer (esquecerEscolhidos): a leitura da DANFE no celular a lê pelo `uri`. */
export async function escolherFoto(manter = false, _camera = true, tipos = 'image/*'): Promise<Foto | undefined> {
  if (tipos.includes('pdf')) {
    const escolhido = await escolherArquivo(tipos.split(','));
    if (!escolhido) return undefined;
    const corpo = Uint8Array.from(atob(escolhido.base64), (c) => c.charCodeAt(0));
    const pdf = corpo[0] === 0x25 && corpo[1] === 0x50; // "%P": o servidor confere de novo pelo conteúdo
    return { tipo: pdf ? 'application/pdf' : corpo[0] === 0x89 ? 'image/png' : 'image/jpeg', corpo };
  }
  let foto: ImagePicker.ImagePickerAsset | undefined;
  try {
    foto = (await ImagePicker.launchImageLibraryAsync({ mediaTypes: ['images'], quality: 0.9 })).assets?.[0];
    return foto && { tipo: foto.mimeType ?? 'image/jpeg', corpo: (await new File(foto.uri).bytes()) as Uint8Array<ArrayBuffer>, uri: foto.uri };
  } catch (erro) {
    esquecerEscolhidos();
    throw erro;
  } finally {
    if (!foto || !manter) esquecerEscolhidos();
  }
}
