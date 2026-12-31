// A casca (src/casca.tsx) muda com a largura, e a tela dentro dela continua a mesma.
import { useState } from 'react';
import { Text, TextInput, View } from 'react-native';
import { fireEvent, render, screen } from '@testing-library/react-native';

let mockLargura = 834;
jest.mock('react-native/Libraries/Utilities/useWindowDimensions', () => ({ __esModule: true, default: () => ({ width: mockLargura, height: 900, scale: 1, fontScale: 1 }) }));
let mockCaminho = '/nota';
jest.mock('expo-router', () => ({ usePathname: () => mockCaminho, useGlobalSearchParams: () => ({}), Link: ({ children }: { children: unknown }) => children }));
jest.mock('../src/lado', () => ({ Lado: () => null }));
import { Casca } from '../src/casca';

function Tela() {
  const [v, setV] = useState('');
  return <View><TextInput aria-label="Campo" value={v} onChangeText={setV} /><Text>{`valor:${v}`}</Text></View>;
}
it.each(['/nota', '/frete/publicar'])('girar o tablet não apaga o que a pessoa digitou em %s', async (caminho) => {
  mockCaminho = caminho;
  mockLargura = 834;
  const { rerender } = await render(<Casca><Tela /></Casca>);
  await fireEvent.changeText(screen.getByLabelText('Campo'), 'arroz');
  expect(screen.getByText('valor:arroz')).toBeTruthy();
  mockLargura = 1194;
  await rerender(<Casca><Tela /></Casca>);
  expect(screen.getByText('valor:arroz')).toBeTruthy();
});
