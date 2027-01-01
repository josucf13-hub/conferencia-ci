// O QR do CT-e e do MDF-e no app instalado, desenhado com View: a matriz vem do mesmo zxing da web (qr.tsx).
import QRCodeDecoderErrorCorrectionLevel from '@zxing/library/cjs/core/qrcode/decoder/ErrorCorrectionLevel';
import QRCodeEncoder from '@zxing/library/cjs/core/qrcode/encoder/Encoder'; // só o que desenha, sem os leitores do navegador
import { useMemo } from 'react';
import { PixelRatio, useWindowDimensions, View } from 'react-native';

const LADO = 280;
const MARGEM = 4; // módulos brancos em volta, os da norma do QR

/** As faixas pretas de cada linha: módulos seguidos viram uma View só. */
function faixas(texto: string) {
  const linhas = QRCodeEncoder.encode(texto, QRCodeDecoderErrorCorrectionLevel.L).getMatrix().getArray();
  const pretas = linhas.flatMap((linha, y) => {
    const juntas: { x: number; y: number; largura: number }[] = [];
    linha.forEach((modulo, x) => {
      const ultima = juntas.at(-1);
      if (!modulo) return;
      if (ultima && ultima.x + ultima.largura === x) ultima.largura++;
      else juntas.push({ x, y, largura: 1 });
    });
    return juntas;
  });
  return { modulos: linhas.length + 2 * MARGEM, pretas };
}

export function Qr({ texto, rotulo }: { texto: string; rotulo: string }) {
  const { modulos, pretas } = useMemo(() => faixas(texto), [texto]);
  const lado = Math.min(LADO, useWindowDimensions().width - 80); // encolhe no celular estreito sem cortar, como na web
  // Pontos inteiros da tela por módulo: com fração, o arredondamento deixa riscos entre as faixas.
  const um = Math.max(1, Math.floor((lado * PixelRatio.get()) / modulos)) / PixelRatio.get();
  return (
    <View accessible role="img" accessibilityLabel={rotulo} style={{ width: modulos * um, height: modulos * um, backgroundColor: '#FFFFFF' }}>
      {pretas.map(({ x, y, largura }) => (
        <View key={`${y}-${x}`} style={{ position: 'absolute', left: (x + MARGEM) * um, top: (y + MARGEM) * um, width: largura * um, height: um, backgroundColor: '#000000' }} />
      ))}
    </View>
  );
}
