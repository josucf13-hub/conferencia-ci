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
import { useFocusEffect } from 'expo-router';
import { useCallback, useEffect, useRef, useState } from 'react';
import { Pressable, Text, View, type TextStyle } from 'react-native';

import './code128';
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
    // `decode` jogaria as dicas fora.
    const texto = leitor.decodeWithState(new BinaryBitmap(new HybridBinarizer(new RGBLuminanceSource(cinza, largura, altura)))).getText();
    return conferirNoAparelho(texto);
  } catch {
    return null; // nenhum código de barras na imagem
  }
}

// Câmera de trás no vídeo dado. Chama `aoLer` com cada chave que passa na conferência do aparelho.
export async function lerDaCamera(video: HTMLVideoElement, aoLer: (c: Conferencia) => void, aoErrar: (erro: string) => void, modelo = '55') {
  const leitor = new BrowserMultiFormatReader(DICAS, { delayBetweenScanAttempts: 150 });
  // A 640 x 480, o padrão, o código da DANFE só tem pixels bastantes se encher o quadro.
  const camera = { facingMode: 'environment', width: { ideal: 1920 }, height: { ideal: 1080 } };
  return leitor.decodeFromConstraints({ video: camera }, video, (resultado) => {
    if (!resultado) return;
    const conferida = conferirNoAparelho(resultado.getText(), modelo);
    if (conferida.erro) aoErrar(conferida.erro);
    else aoLer(conferida);
  });
}

export const ESPERA_DO_CODIGO = 10_000; // sem ler até aqui, a tela oferece os outros jeitos
const outroJeito = (modelo: string) =>
  modelo === '55' ? 'Tire uma foto da DANFE, envie o arquivo da nota ou digite os 44 números.' : 'Digite os 44 números da chave.';

// O leitor pronto para a tela: vídeo, lanterna quando o aparelho deixa e o aviso de dígito errado ou de chave
// em outra Nota. Para de ler na primeira chave boa e quando a pessoa sai da
// tela; no app instalado, leitor.native.tsx. Com `modelo` e `conferir`, lê o CT-e ou o MDF-e da transportadora (#86).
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

  useFocusEffect(useCallback(() => {
    let ativo: IScannerControls | undefined;
    let lido = false;
    let saiu = false;
    const relogio = setTimeout(() => setErro(`Não deu para ler o código até agora. ${outroJeito(modelo)}`), ESPERA_DO_CODIGO);
    const ler = async (c: Conferencia) => {
      if (lido) return;
      lido = true;
      clearTimeout(relogio);
      ativo?.stop();
      const conferida = await (conferir ?? ((chave: string) => conferirChave(chave, nota)))(c.chave).catch((e) => ({ ...c, erro: porque(e) }));
      if (conferida.erro) setErro(conferida.erro);
      else chamarDeVolta.current(conferida);
    };
    lerDaCamera(video.current as HTMLVideoElement, ler, setErro, modelo)
      .then((c) => {
        if (saiu || lido) return c.stop(); // a câmera abriu depois de a pessoa sair
        ativo = c;
        setControles(c);
      })
      .catch(() => {
        clearTimeout(relogio);
        setErro(`Não conseguimos abrir a câmera. ${outroJeito(modelo)}`);
      });
    return () => {
      saiu = true;
      clearTimeout(relogio);
      ativo?.stop();
    };
  }, [nota, modelo]));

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
