import { act, fireEvent, render, screen } from '@testing-library/react-native';
import { useState } from 'react';
import { Text } from 'react-native';

import { CampoBanco, CampoNcm, CampoSeguradora, esquecerBancos, esquecerSeguradoras } from '../src/lista-oficial';

const BANCOS = [['001', 'Banco do Brasil S.A.'], ['104', 'CAIXA ECONOMICA FEDERAL'], ['260', 'NU PAGAMENTOS S.A.']];
const SOJA = { codigo: '12019000', descricao: 'Soja, mesmo triturada > Outras' };
const SEGURADORAS = [
  { cnpj: '61198164000160', nome: 'Porto', razao_social: 'PORTO SEGURO COMPANHIA DE SEGUROS GERAIS', nomes_antigos: '' },
  { cnpj: '33164021000100', nome: 'Tokio Marine', razao_social: 'TOKIO MARINE SEGURADORA S.A.', nomes_antigos: '' },
  { cnpj: '61550141000172', nome: 'Yelum', razao_social: 'YELUM SEGUROS S.A', nomes_antigos: 'Liberty Seguros' },
];
let pedidos: string[];
let semRede: boolean;

beforeEach(() => {
  jest.useFakeTimers();
  esquecerBancos();
  esquecerSeguradoras();
  pedidos = [];
  semRede = false;
  globalThis.fetch = jest.fn(async (url: string) => {
    if (semRede) throw new TypeError('Failed to fetch');
    pedidos.push(decodeURIComponent(url.split('listas.')[1]));
    if (url.includes('seguradoras')) return { ok: true, json: async () => ({ message: SEGURADORAS }) };
    if (url.includes('consulta.cnpj')) return { ok: true, json: async () => ({ message: { nome: 'SEGURADORA FICTICIA DO INTERIOR DO BRASIL SA' } }) };
    const message = url.includes('bancos') ? BANCOS : /soja|12019000/i.test(url) ? [SOJA] : [];
    return { ok: true, json: async () => ({ message }) };
  }) as unknown as typeof fetch;
});
afterEach(() => jest.useRealTimers());
const esperar = () => act(async () => { await jest.advanceTimersByTimeAsync(400); });

function Tela({ Qual, inicial = '', ...resto }: { Qual: typeof CampoBanco | typeof CampoNcm; inicial?: string; produto?: string }) {
  const [valor, setValor] = useState(inicial);
  return (
    <>
      <Qual rotulo="Resposta" valor={valor} mudar={setValor} {...resto} />
      <Text>{`guardado: ${valor}`}</Text>
    </>
  );
}

it('o banco se acha pelo nome, sem acento, e se guarda o código', async () => {
  await render(<Tela Qual={CampoBanco} />);
  await fireEvent.changeText(screen.getByLabelText('Resposta'), 'econômica');
  await esperar();
  await fireEvent.press(screen.getByRole('button', { name: '104 CAIXA ECONOMICA FEDERAL' }));
  expect(screen.getByText('guardado: 104')).toBeTruthy();
  expect(screen.getByRole('button', { name: 'Resposta: 104 CAIXA ECONOMICA FEDERAL. Trocar' })).toBeTruthy();
});

it('quem sabe o número digita, com ou sem internet', async () => {
  semRede = true;
  await render(<Tela Qual={CampoBanco} />);
  await fireEvent.changeText(screen.getByLabelText('Resposta'), '260');
  await esperar();
  expect(screen.getByText('guardado: 260')).toBeTruthy();
  await fireEvent(screen.getByLabelText('Resposta'), 'blur');
  await esperar();
  expect(screen.getByRole('button', { name: 'Resposta: 260. Trocar' })).toBeTruthy();
});

it('texto que não é da lista não se guarda e a tela diz', async () => {
  await render(<Tela Qual={CampoBanco} inicial="001" />);
  await esperar();
  await fireEvent.press(screen.getByRole('button', { name: 'Resposta: 001 Banco do Brasil S.A.. Trocar' }));
  await fireEvent.changeText(screen.getByLabelText('Resposta'), 'banco da esquina');
  await esperar();
  expect(screen.getByText('guardado: ')).toBeTruthy();
  await fireEvent(screen.getByLabelText('Resposta'), 'blur');
  await esperar();
  expect(screen.getByRole('alert')).toHaveTextContent('Não achamos. Digite o nome do banco ou os 3 números.');
});

it('o NCM se busca por palavra no servidor, uma vez só depois que a pessoa para de digitar', async () => {
  await render(<Tela Qual={CampoNcm} />);
  for (const texto of ['so', 'soj', 'soja']) await fireEvent.changeText(screen.getByLabelText('Resposta'), texto);
  await esperar();
  expect(pedidos).toEqual(['buscar_ncm?texto=soja']);
  await fireEvent.press(screen.getByRole('button', { name: '12019000 Soja, mesmo triturada > Outras' }));
  expect(screen.getByText('guardado: 12019000')).toBeTruthy();
});

it('o NCM vazio oferece os do produto da carga, e nada se marca sozinho', async () => {
  await render(<Tela Qual={CampoNcm} produto="SOJA EM GRAOS" />);
  await esperar();
  expect(pedidos).toEqual(['buscar_ncm?texto=SOJA EM GRAOS']);
  expect(screen.getByRole('button', { name: '12019000 Soja, mesmo triturada > Outras' })).toBeTruthy();
  expect(screen.getByText('guardado: ')).toBeTruthy();
});

it('sem código que sirva, o NCM diz o que digitar em vez de oferecer outro produto', async () => {
  await render(<Tela Qual={CampoNcm} produto="RACAO PARA GADO" />);
  await esperar();
  expect(screen.getByText('Não achamos. Digite o nome da carga ou os 8 números.')).toBeTruthy();
  expect(screen.queryByRole('alert')).toBeNull(); // ela ainda não errou nada
});

let guardado: Record<string, string>;
function TelaDoSeguro({ inicial = {} }: { inicial?: Record<string, string> }) {
  const [valor, setValor] = useState<Record<string, string>>(inicial);
  guardado = valor;
  return <CampoSeguradora valor={valor} mudar={(novo) => setValor((atual) => ({ ...atual, ...novo(atual) }))} />;
}

it('a seguradora se acha pelo nome antigo, e vêm o CNPJ e a razão social', async () => {
  await render(<TelaDoSeguro />);
  await fireEvent.changeText(screen.getByLabelText('Seguradora'), 'liberty seguros');
  await esperar();
  expect(screen.getByText('CNPJ 61.550.141/0001-72, antes Liberty Seguros')).toBeTruthy();
  await fireEvent.press(screen.getByRole('button', { name: 'Yelum YELUM SEGUROS S.A' }));
  await esperar();
  expect(guardado).toEqual({ seguradora: 'YELUM SEGUROS S.A', seguradora_cnpj: '61550141000172' });
  expect(screen.getByRole('button', { name: 'Seguradora: YELUM SEGUROS S.A, CNPJ 61.550.141/0001-72. Trocar' })).toBeTruthy();
  expect(screen.queryByText('Não achei a minha')).toBeNull();
});

it('a palavra seguros não atrapalha, e a razão social comprida cabe nas 30 letras do MDF-e', async () => {
  await render(<TelaDoSeguro />);
  await fireEvent.changeText(screen.getByLabelText('Seguradora'), 'Tokio Marine Seguros');
  await esperar();
  expect(screen.getByRole('button', { name: 'Tokio Marine TOKIO MARINE SEGURADORA S.A.' })).toBeTruthy();
  await fireEvent.changeText(screen.getByLabelText('Seguradora'), 'Porto Seguro');
  await esperar();
  await fireEvent.press(screen.getByRole('button', { name: /^Porto PORTO SEGURO/ }));
  await esperar();
  expect(guardado).toEqual({ seguradora: 'PORTO SEGURO COMPANHIA', seguradora_cnpj: '61198164000160' });
});

it('quem não acha a sua digita o CNPJ, e pode voltar para a lista', async () => {
  await render(<TelaDoSeguro />);
  await fireEvent.changeText(screen.getByLabelText('Seguradora'), 'Inexistente');
  await esperar();
  expect(screen.getByText(/Não achamos/)).toBeTruthy();
  await fireEvent.press(screen.getByRole('button', { name: 'Não achei a minha' }));
  await fireEvent.changeText(screen.getByLabelText('CNPJ da seguradora'), '55666777000181');
  await esperar();
  expect(guardado).toEqual({ seguradora: 'SEGURADORA FICTICIA', seguradora_cnpj: '55666777000181' });
  expect(screen.getByLabelText('CNPJ da seguradora')).toBeTruthy(); // não fecha enquanto a pessoa digita
  await fireEvent.press(screen.getByRole('button', { name: 'Escolher a seguradora pelo nome' }));
  expect(screen.queryByLabelText('CNPJ da seguradora')).toBeNull();
  expect(screen.getByLabelText('Seguradora')).toBeTruthy();
});

it('sem internet os dois campos aparecem para digitar, e a seguradora já guardada continua à vista', async () => {
  semRede = true;
  const { unmount } = await render(<TelaDoSeguro />);
  await esperar();
  expect(screen.getByLabelText('CNPJ da seguradora')).toBeTruthy();
  await unmount();
  await render(<TelaDoSeguro inicial={{ seguradora: 'SEGURADORA DO TAC', seguradora_cnpj: '55666777000181' }} />);
  await esperar();
  expect(screen.getByRole('button', { name: 'Seguradora: SEGURADORA DO TAC, CNPJ 55.666.777/0001-81. Trocar' })).toBeTruthy();
});
