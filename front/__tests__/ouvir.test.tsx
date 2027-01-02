import { Platform } from 'react-native';
import { act, fireEvent, render, screen } from '@testing-library/react-native';

import { SeisNumeros } from '../src/componentes';
import { real } from '../src/formatos';
import { Ouvir, semZeroCentavos } from '../src/ouvir';

const mockVoz = { speak: jest.fn(), stop: jest.fn(async () => {}) };
jest.mock('expo-speech', () => ({ speak: (...a: unknown[]) => mockVoz.speak(...a), stop: () => mockVoz.stop() }));

it('Ouvir lê em português, o segundo toque cala, e sair da placa também', async () => {
  const { unmount } = await render(<Ouvir texto="Autorizada. O caminhão pode sair." />);
  const botao = () => screen.getByRole('button', { name: 'Ouvir esta placa' });
  await fireEvent.press(botao());
  expect(mockVoz.speak).toHaveBeenCalledWith('Autorizada. O caminhão pode sair.', expect.objectContaining({ language: 'pt-BR' }));
  await fireEvent.press(botao());
  expect(mockVoz.speak).toHaveBeenCalledTimes(1);
  await fireEvent.press(botao());
  await act(async () => mockVoz.speak.mock.calls[1][1].onDone()); // acabou de falar: o próximo toque fala de novo
  await fireEvent.press(botao());
  expect(mockVoz.speak).toHaveBeenCalledTimes(3);
  mockVoz.stop.mockClear();
  await unmount();
  expect(mockVoz.stop).toHaveBeenCalled();
});

it('no iPhone, enquanto fala, a dica do silencioso aparece; nos outros, não', async () => {
  const aparelho = jest.replaceProperty(Platform, 'OS', 'android');
  const falar = () => fireEvent.press(screen.getByRole('button', { name: 'Ouvir esta placa' }));
  const dica = () => screen.queryByText('Sem som? Tire o celular do silencioso.');
  await render(<Ouvir texto="Autorizada." />);
  await falar();
  expect(dica()).toBeNull();
  await falar();
  aparelho.replaceValue('ios');
  await falar();
  expect(dica()).toBeTruthy();
  await falar();
  expect(dica()).toBeNull();
  aparelho.restore();
});

it('o valor inteiro se fala sem os zero centavos, e o quebrado com eles', async () => {
  expect(semZeroCentavos(`Frete: ${real(4500)}. Recebe ${real(3990.5)} e ${real(0.05)}.`).replace(/\s/g, ' ')).toBe('Frete: R$ 4.500. Recebe R$ 3.990,50 e R$ 0,05.');
  await render(<Ouvir texto={`Frete: ${real(4500)}.`} />);
  await fireEvent.press(screen.getByRole('button', { name: 'Ouvir esta placa' }));
  expect(mockVoz.speak.mock.lastCall?.[0]).not.toContain(',00');
});

it('as seis casas aceitam colar com traço, cortam em 6 e escondem o PIN até tocar no olho', async () => {
  const mudar = jest.fn();
  const { rerender } = await render(<SeisNumeros rotulo="Seu PIN" valor="" mudar={mudar} secreto />);
  await fireEvent.changeText(screen.getByLabelText('Seu PIN'), '48-17 293');
  expect(mudar).toHaveBeenCalledWith('481729');
  await rerender(<SeisNumeros rotulo="Seu PIN" valor="48" mudar={mudar} secreto />);
  expect(screen.queryByText('4', { includeHiddenElements: true })).toBeNull();
  await fireEvent.press(screen.getByRole('button', { name: 'Mostrar o PIN' }));
  expect(screen.getByText('4', { includeHiddenElements: true })).toBeTruthy();
});
