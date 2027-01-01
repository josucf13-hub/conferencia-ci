import { BinaryBitmap, HybridBinarizer, QRCodeReader, RGBLuminanceSource } from '@zxing/library';
import { render, screen } from '@testing-library/react-native';
import { Dimensions, PixelRatio, StyleSheet } from 'react-native';

import { Qr } from '../../src/qr';

/** O que está pintado na tela, ponto a ponto, lido por outro leitor: é o que a câmera da fiscalização vê. */
function lerDaTela(rotulo: string) {
  const quadro = screen.getByLabelText(rotulo);
  const { width, backgroundColor } = StyleSheet.flatten(quadro.props.style);
  const px = (v: number) => Math.round(v * PixelRatio.get());
  const lado = px(width);
  const pontos = new Uint8ClampedArray(lado * lado).fill(backgroundColor === '#FFFFFF' ? 255 : 0);
  for (const faixa of quadro.children as unknown as { props: { style: object } }[]) {
    const f = StyleSheet.flatten(faixa.props.style) as Record<'left' | 'top' | 'width' | 'height', number> & { backgroundColor: string };
    expect(f.backgroundColor).toBe('#000000');
    for (let y = px(f.top); y < px(f.top + f.height); y++) pontos.fill(0, y * lado + px(f.left), y * lado + px(f.left + f.width));
  }
  return { lado, pontos, texto: new QRCodeReader().decode(new BinaryBitmap(new HybridBinarizer(new RGBLuminanceSource(pontos, lado, lado)))).getText() };
}

const MDFE = `https://dfe-portal.svrs.rs.gov.br/mdfe/qrCode?chMDFe=${'5226'.padEnd(44, '1')}&tpAmb=2`;
it.each([
  ['o do MDF-e', MDFE],
  ['o do MDF-e em contingência, com a assinatura', `${MDFE}&sign=${'aB3+/xYz9'.repeat(38)}==`], // RSA de 2048 bits em base64: 344 letras
])('o QR desenhado no app instalado volta ao mesmo texto: %s', async (_, texto) => {
  await render(<Qr texto={texto} rotulo="QR do MDF-e para a fiscalização" />);
  const lido = lerDaTela('QR do MDF-e para a fiscalização');
  expect(lido.texto).toBe(texto);
  expect(lido.lado / PixelRatio.get()).toBeLessThanOrEqual(280);
  // A margem branca: a primeira linha e a primeira coluna pretas só depois de 4 módulos.
  const primeira = lido.pontos.indexOf(0);
  const modulo = Math.floor(primeira / lido.lado) / 4;
  expect(Number.isInteger(modulo)).toBe(true);
  expect(primeira % lido.lado).toBe(4 * modulo);
});

it('no celular estreito o QR encolhe sem cortar e ainda é lido', async () => {
  const tela = { width: 320, height: 568, scale: PixelRatio.get(), fontScale: 1 };
  const antes = Dimensions.get('window');
  Dimensions.set({ window: tela });
  try {
    await render(<Qr texto={MDFE} rotulo="QR do MDF-e para a fiscalização" />);
    const lido = lerDaTela('QR do MDF-e para a fiscalização');
    expect(lido.texto).toBe(MDFE);
    expect(lido.lado / PixelRatio.get()).toBeLessThanOrEqual(240);
  } finally {
    Dimensions.set({ window: antes });
  }
});
