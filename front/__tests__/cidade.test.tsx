import { fireEvent, render, screen } from '@testing-library/react-native';
import { useState } from 'react';
import { Text } from 'react-native';

import { CampoCidade } from '../src/cidade';

function Tela() {
  const [d, setD] = useState({ municipio: '', uf: 'GO' });
  return (
    <>
      <CampoCidade rotulo="Cidade" valor={d.municipio} uf={d.uf} mudar={(municipio) => setD({ ...d, municipio })} escolher={(municipio, uf) => setD({ municipio, uf })} />
      <Text>{`UF ${d.uf}`}</Text>
    </>
  );
}

it('três letras mostram as cidades, e o toque preenche a cidade e a UF', async () => {
  globalThis.fetch = jest.fn(async () => ({ ok: true, status: 200, json: async () => ({ message: [{ municipio: 'Uberlândia', uf: 'MG' }] }) })) as unknown as typeof fetch;
  await render(<Tela />);
  await fireEvent.changeText(screen.getByLabelText('Cidade'), 'ub');
  await new Promise((r) => setTimeout(r, 400));
  expect(globalThis.fetch).not.toHaveBeenCalled();

  await fireEvent.changeText(screen.getByLabelText('Cidade'), 'uberl');
  await fireEvent.press(await screen.findByRole('button', { name: 'Uberlândia (MG)' }));
  expect(screen.getByLabelText('Cidade').props.value).toBe('Uberlândia');
  expect(screen.getByText('UF MG')).toBeTruthy();
  expect(screen.queryByRole('button', { name: 'Uberlândia (MG)' })).toBeNull();
});

it('sem internet, continua um campo de texto', async () => {
  globalThis.fetch = jest.fn(async () => Promise.reject(new Error('sem rede'))) as unknown as typeof fetch;
  await render(<Tela />);
  await fireEvent.changeText(screen.getByLabelText('Cidade'), 'Goianira');
  await new Promise((r) => setTimeout(r, 400));
  expect(screen.getByLabelText('Cidade').props.value).toBe('Goianira');
});
