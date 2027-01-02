import { fireEvent, render, screen, waitFor } from '@testing-library/react-native';
import { Linking } from 'react-native';

import { Telefones } from '../src/telefones';

// Formato de rota.frete.telefone (rota/frete/test_telefone.py). Números FICTÍCIOS.
let chamadas: { metodo: string; corpo: any }[] = [];
let telas: unknown[] = [];
beforeEach(() => {
  chamadas = [];
  globalThis.fetch = jest.fn(async (url: string, init?: { body?: string }) => {
    const metodo = url.split('?')[0].split('.').pop() as string;
    chamadas.push({ metodo, corpo: init?.body ? JSON.parse(init.body) : undefined });
    return { json: async () => ({ message: metodo === 'ver' ? telas.shift() : { telefone: '6233330000' } }) };
  }) as unknown as typeof fetch;
});

test('o número só vem quando a pessoa pede, sai no formato do Brasil e liga com um toque', async () => {
  const ligar = jest.spyOn(Linking, 'openURL').mockResolvedValue(undefined);
  telas = [{ contatos: [{ quem: 'Quem dirige', nome: 'JOSE DO VOLANTE', telefone: '61988887777' }, { quem: 'Caminhoneiro', nome: 'ZE DA ESTRADA', telefone: null }], falta_o_meu: false }];
  await render(<Telefones frete="F1" />);
  expect(chamadas).toEqual([]);
  await fireEvent.press(screen.getByRole('button', { name: 'Ver o telefone para combinar' }));
  await fireEvent.press(await screen.findByRole('button', { name: 'Ligar para (61) 98888-7777' }));
  expect(ligar).toHaveBeenCalledWith('tel:+5561988887777');
  expect(screen.getByText('Ainda não informou o telefone.')).toBeTruthy();
  expect(screen.queryByLabelText('Telefone da sua Empresa, com DDD')).toBeNull();
});

test('a Empresa sem telefone informa ali mesmo, e o pedido some', async () => {
  const contatos = [{ quem: 'Caminhoneiro', nome: 'ZE DA ESTRADA', telefone: '61999990001' }];
  telas = [{ contatos, falta_o_meu: true }, { contatos, falta_o_meu: false }];
  await render(<Telefones frete="F1" />);
  await fireEvent.press(screen.getByRole('button', { name: 'Ver o telefone para combinar' }));
  await fireEvent.changeText(await screen.findByLabelText('Telefone da sua Empresa, com DDD'), '6233330000');
  await fireEvent.press(screen.getByRole('button', { name: 'Guardar o telefone' }));
  await waitFor(() => expect(chamadas.map((c) => c.metodo)).toEqual(['ver', 'informar', 'ver']));
  expect(chamadas[1].corpo.telefone.replace(/\D/g, '')).toBe('6233330000');
  await waitFor(() => expect(screen.queryByLabelText('Telefone da sua Empresa, com DDD')).toBeNull());
});
