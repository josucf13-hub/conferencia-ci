// A câmera que lê o código de barras da DANFE na web (#56). No app instalado: leitor.native.tsx.
import { BrowserMultiFormatReader, type IScannerControls } from '@zxing/browser';
import {
  BarcodeFormat,
  BinaryBitmap,
  DecodeHintType,
  HybridBinarizer,
  MultiFormatReader,
  RGBLuminanceSource,
} from '@zxing/library';
import { useEffect, useRef, useState } from 'react';
import { Pressable, Text, View, type TextStyle } from 'react-native';

import { conferirChave, conferirNoAparelho, type Conferencia } from './danfe';
import { porque } from './mensagem';
import { alvo, cor, raio } from './tema';

// O código de barras da DANFE é Code 128 com a chave (MOC, Anexo II); ler só ele evita leitura falsa.
const DICAS = new Map<DecodeHintType, unknown>([
  [DecodeHintType.POSSIBLE_FORMATS, [BarcodeFormat.CODE_128]],
  [DecodeHintType.TRY_HARDER, true],
]);

// Lê a chave de uma imagem em tons de cinza (um byte por pixel). Usada nos testes e para foto já tirada.
export function lerImagem(cinza: Uint8ClampedArray, largura: number, altura: number) {
  const leitor = new MultiFormatReader();
  leitor.setHints(DICAS);
  try {
    const texto = leitor.decode(new BinaryBitmap(new HybridBinarizer(new RGBLuminanceSource(cinza, largura, altura)))).getText();
    return conferirNoAparelho(texto);
  } catch {
    return null; // nenhum código de barras na imagem
  }
}

// Câmera de trás no vídeo dado. Chama `aoLer` com cada chave que passa na conferência do aparelho.
export async function lerDaCamera(video: HTMLVideoElement, aoLer: (c: Conferencia) => void, aoErrar: (erro: string) => void, modelo = '55') {
  const leitor = new BrowserMultiFormatReader(DICAS);
  return leitor.decodeFromConstraints({ video: { facingMode: 'environment' } }, video, (resultado) => {
    if (!resultado) return;
    const conferida = conferirNoAparelho(resultado.getText(), modelo);
    if (conferida.erro) aoErrar(conferida.erro);
    else aoLer(conferida);
  });
}

// O leitor pronto para a tela: vídeo, lanterna quando o aparelho deixa e o aviso de dígito errado ou de chave
// em outra Nota. No app instalado: leitor.native.tsx. Para de ler na primeira chave boa. Com `modelo` e
// `conferir`, lê o CT-e ou o MDF-e da transportadora (#86).
export function LeitorDaDanfe({ aoLer, nota, estilo, modelo = '55', conferir }: {
  aoLer: (c: Conferencia) => void; nota?: string; estilo?: TextStyle; modelo?: string; conferir?: (chave: string) => Promise<Conferencia>;
}) {
  const video = useRef<HTMLVideoElement>(null);
  const chamarDeVolta = useRef(aoLer); // a tela recria aoLer a cada render; a câmera não reabre por isso
  useEffect(() => {
    chamarDeVolta.current = aoLer;
  });
  const [controles, setControles] = useState<IScannerControls>();
  const [lanterna, setLanterna] = useState(false);
  const [erro, setErro] = useState<string>();

  useEffect(() => {
    let ativo: IScannerControls | undefined;
    let lido = false;
    const ler = async (c: Conferencia) => {
      if (lido) return;
      lido = true;
      ativo?.stop();
      const conferida = await (conferir ?? ((chave: string) => conferirChave(chave, nota)))(c.chave).catch((e) => ({ ...c, erro: porque(e) }));
      if (conferida.erro) setErro(conferida.erro);
      else chamarDeVolta.current(conferida);
    };
    lerDaCamera(video.current as HTMLVideoElement, ler, setErro, modelo)
      .then((c) => {
        ativo = c;
        setControles(c);
      })
      .catch(() => setErro('Não conseguimos abrir a câmera. Permita o uso da câmera ou envie o PDF.'));
    return () => ativo?.stop();
  }, [nota, modelo]);

  return (
    <View>
      <video ref={video} muted playsInline style={{ width: '100%', borderRadius: raio.placa, marginTop: 8 }} />
      {controles?.switchTorch && (
        <Pressable
          accessibilityRole="button"
          onPress={() => controles.switchTorch?.(!lanterna).then(() => setLanterna(!lanterna))}
          style={{ minHeight: alvo.minimo, justifyContent: 'center' }}
        >
          <Text style={[estilo, { color: cor.acao, fontWeight: '700', textDecorationLine: 'underline' }]}>{lanterna ? 'Desligar a lanterna' : 'Ligar a lanterna'}</Text>
        </Pressable>
      )}
      {erro && (
        <Text accessibilityRole="alert" style={[estilo, { color: cor.erro, fontWeight: '700' }]}>
          {erro}
        </Text>
      )}
    </View>
  );
}
