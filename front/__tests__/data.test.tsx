import { fireEvent, render, screen } from '@testing-library/react-native';

import { CampoData, dia } from '../src/data';

it('Hoje e Amanhã seguem o relógio do aparelho, também às 22h e na virada do mês', async () => {
  jest.useFakeTimers({ now: new Date(2027, 0, 31, 22, 0) });
  const mudar = jest.fn();
  await render(<CampoData rotulo="Início previsto da viagem" valor="" mudar={mudar} atalhos />);
  await fireEvent.press(screen.getByRole('button', { name: 'Hoje: Início previsto da viagem' }));
  await fireEvent.press(screen.getByRole('button', { name: 'Amanhã: Início previsto da viagem' }));
  expect(mudar.mock.calls).toEqual([['2027-01-31'], ['2027-02-01']]);
  expect(dia()).toBe('2027-01-31');
  jest.useRealTimers();
});
