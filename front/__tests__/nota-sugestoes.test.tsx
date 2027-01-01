import { act, fireEvent, renderRouter, screen } from 'expo-router/testing-library';

// O que o app já sabe entra com um toque, e nunca sozinho (rota.emissor.notas.recentes; a regra de cada campo está em sugestoes.test.ts).
jest.mock('../src/aparelho', () => ({ assinatura: async () => ({}) }));

const recentes = [{
  creation: '2026-12-28 10:00:00', veiculo: 'V1', origem_municipio: 'Goiânia', origem_uf: 'GO', destino_municipio: 'Uberlândia', destino_uf: 'MG',
  valor_frete: 4500, distancia_km: 430, seguro_responsavel: '1', toma: '0', entregas: 0, eixos: 5,
  participantes: [
    { papel: 'Remetente', documento: '11222333000181', nome: 'ATACADO FICTICIO', municipio: 'Goiânia', uf: 'GO', cep: '74000000' },
    { papel: 'Destinatário', documento: '44555666000181', nome: 'MERCADO FICTICIO', municipio: 'Uberlândia', uf: 'MG', cep: '38400000' },
  ],
}];
const respostas: Record<string, unknown> = {
  recentes, mdfe_abertos: [], cep: { municipio: 'Uberlândia', uf: 'MG' }, cnpj: { nome: 'SEGURADORA FICTICIA SA' },
};
const abrir = async () => {
  globalThis.fetch = jest.fn(async (url: string) => ({ json: async () => ({ message: respostas[url.split('?')[0].split('.').pop() as string] }) })) as unknown as typeof fetch;
  await renderRouter('./src/app', { initialUrl: '/nota' });
  await fireEvent.press(await screen.findByRole('button', { name: 'Preencher à mão' }));
  await act(async () => {});
};
const valor = (rotulo: string) => screen.getByLabelText(rotulo).props.value;

it('a segunda Nota igual se preenche tocando: clientes, frete e distância', async () => {
  await abrir();
  expect(valor('Nome do remetente')).toBeFalsy(); // nada entra sem o toque
  await fireEvent.press(screen.getByRole('button', { name: 'ATACADO FICTICIO' }));
  await fireEvent.press(screen.getByRole('button', { name: 'MERCADO FICTICIO' }));
  expect(valor('CPF ou CNPJ do remetente')).toBe('11.222.333/0001-81');
  await fireEvent.press(screen.getByRole('button', { name: 'Goiânia (GO)' }));
  await fireEvent.press(screen.getByRole('button', { name: 'Uberlândia (MG)' }));
  await fireEvent.press(screen.getByRole('button', { name: /^R\$\s4\.500,00$/ }));
  expect(valor('Valor do frete que você recebe (R$)')).toMatch(/4\.500/);
  expect(screen.queryByRole('button', { name: /^R\$\s4\.500,00$/ })).toBeNull(); // preenchido, a sugestão sai
  await fireEvent.press(screen.getByRole('button', { name: '430 km' }));
  await fireEvent.press(screen.getByRole('button', { name: '74000-000' }));
  expect(valor('CEP onde carrega')).toBe('74000-000');
  expect(screen.getByText('5 eixos (os da sua última viagem)')).toBeTruthy();
});

it('o CEP digitado traz a cidade, e o CNPJ da seguradora, o nome', async () => {
  await abrir();
  await fireEvent.changeText(screen.getByLabelText('CEP onde descarrega'), '38400000');
  expect(await screen.findByRole('button', { name: 'Cidade de destino: Uberlândia (MG). Trocar' })).toBeTruthy();
  await fireEvent.changeText(screen.getByLabelText('CNPJ da seguradora'), '55666777000181');
  expect(await screen.findByDisplayValue('SEGURADORA FICTICIA SA')).toBeTruthy();
});
