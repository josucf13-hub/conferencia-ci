// Os números do Frete no formato do Brasil: a pessoa lê com ponto, traço e vírgula, e o servidor recebe o mesmo valor de sempre.
import { fireEvent, renderRouter, screen, waitFor } from 'expo-router/testing-library';

import { asPlacas } from '../src/frete';

jest.mock('expo-crypto', () => ({ randomUUID: () => jest.requireActual('node:crypto').randomUUID() }));
jest.mock('../src/rascunho-guardado', () => ({ guardar: async () => {}, listar: async () => [], remover: async () => {}, apagarTudo: async () => {} }));

const chamadas: { metodo: string; corpo?: any }[] = [];
let respostas: Record<string, unknown> = {};
beforeEach(() => {
  chamadas.length = 0;
  globalThis.fetch = jest.fn(async (url: string, init?: { body?: string }) => {
    const metodo = url.split('?')[0].split('.').slice(-2).join('.');
    chamadas.push({ metodo, corpo: init?.body ? JSON.parse(init.body) : undefined });
    return { json: async () => ({ message: respostas[metodo] ?? {} }) };
  }) as unknown as typeof fetch;
});
const enviado = (metodo: string) => chamadas.findLast((c) => c.metodo === metodo)?.corpo;
const abrir = (initialUrl: string, r: Record<string, unknown>) => {
  respostas = { 'carga.sugerir_ponto': { sugerido: null, guardados: [] }, ...r };
  return renderRouter('./src/app', { initialUrl });
};
const apertar = async (name: string | RegExp) => fireEvent.press(await screen.findByRole('button', { name }));
/** Escreve e confere o que a pessoa lê no campo. */
async function digitar(rotulo: string, texto: string, lido: string) {
  await fireEvent.changeText(await screen.findByLabelText(rotulo), texto);
  expect(screen.getByLabelText(rotulo).props.value).toBe(lido);
}
/** Tecla por tecla, em cima do que a máscara já pôs. */
async function teclar(rotulo: string, teclas: string, lido: string) {
  await screen.findByLabelText(rotulo);
  for (const t of teclas) await fireEvent.changeText(screen.getByLabelText(rotulo), screen.getByLabelText(rotulo).props.value + t);
  expect(screen.getByLabelText(rotulo).props.value).toBe(lido);
}

it('cada placa do conjunto sai no formato dela', () => {
  expect(asPlacas('ABC1234, DEF1D23')).toBe('ABC-1234, DEF1D23');
  expect(asPlacas(null)).toBe('');
});

it.each([
  ['4500,00', 'R$ 4.500,00', '4500.00'], ['4500', '4.500,00', '4500.00'], ['4500,5', '4.500,5', '4500.5'], ['850', '850', '850'], ['1234567,89', '1.234.567,89', '1234567.89'],
])('no Frete externo, o valor teclado %s ou colado %s chega como %s', async (teclas, colado, servidor) => {
  await abrir('/frete/externo', { 'externo.abrir': { veiculos: [{ name: 'V1', tipo: 'Tração', placa: 'ABC1234' }], frete: null } });
  expect(await screen.findByText('ABC-1234')).toBeTruthy();
  for (const campo of [teclas, colado]) {
    await fireEvent.changeText(screen.getByLabelText('Valor do frete (R$)'), '');
    if (campo === teclas) for (const t of teclas) await fireEvent.changeText(screen.getByLabelText('Valor do frete (R$)'), screen.getByLabelText('Valor do frete (R$)').props.value + t);
    else await fireEvent.changeText(screen.getByLabelText('Valor do frete (R$)'), colado);
    await apertar('Registrar o Frete externo');
    await waitFor(() => expect(Number(enviado('externo.registrar').valor)).toBe(Number(servidor)));
    chamadas.length = 0;
  }
});

it('no Frete externo, documento, CEP, peso e janela', async () => {
  await abrir('/frete/externo', { 'externo.abrir': { veiculos: [], frete: null } });
  await teclar('CPF ou CNPJ de quem contratou', '52998224725', '529.982.247-25');
  await teclar('Peso (kg)', '12345,678', '12.345,678');
  await teclar('CEP da coleta', '74000000', '74000-000');
  await teclar('Janela da coleta: início (dia/mês/ano hora:minuto)', '301220260800', '30/12/2026 08:00');
  await apertar('Registrar o Frete externo');
  await waitFor(() => expect(enviado('externo.registrar')).toMatchObject({ documento: '52998224725', peso_kg: '12345.678' }));
  expect(enviado('externo.registrar').paradas[0]).toMatchObject({ cep: '74000000', janela_inicio: '2026-12-30 08:00' });
});

it('no contrato por período, o CNPJ aceita letras, e o preço, o percentual e as datas chegam iguais', async () => {
  await abrir('/frete/contratos', { 'periodo.meus': { contratos: [], veiculos: [], pode_propor: true } });
  await digitar('CPF ou CNPJ de quem leva', '12abc34501de35', '12.ABC.345/01DE-35');
  expect(screen.getByLabelText('CPF ou CNPJ de quem leva').props.keyboardType).not.toBe('number-pad');
  await teclar('Valor por km (R$)', '6,75', '6,75');
  await teclar('Adiantamento (% do valor de cada Viagem)', '33,3333', '33,3333');
  await fireEvent.changeText(screen.getByLabelText('Início (dd/mm/aaaa)'), '28122026');
  await fireEvent.changeText(screen.getByLabelText('Fim (dd/mm/aaaa)'), '15/01/2027');
  expect(screen.getByLabelText('Início (dd/mm/aaaa)').props.value).toBe('28/12/2026');
  await apertar('Enviar a proposta');
  await waitFor(() => expect(enviado('periodo.propor')).toMatchObject({ documento: '12ABC34501DE35', valor_km: '6.75', adiantamento: '33.3333', inicio: '2026-12-28', fim: '2027-01-15' }));
});

it('no Transbordo, o peso do servidor com três casas volta do mesmo tamanho', async () => {
  const entrega = { cep: '01000000', municipio: 'São Paulo', uf: 'SP', endereco: 'Av. Fictícia, 20', janela_inicio: '2026-12-31 08:00:00', janela_fim: '2027-01-01 08:00:00', tem_internet: 0 };
  await abrir('/frete/publicar?transbordo=O1', {
    'prioridade.entidades': [], 'carga.publicar': { name: 'CARGA-2' },
    'ocorrencia.restante': { tipo_carga: 'Carga Geral', eixos: 3, produto: 'Arroz', ncm: '10063021', peso_kg: 12.345, impedimento: null, rota: 'x', entrega },
  });
  await waitFor(() => expect(screen.getByLabelText('CEP da entrega').props.value).toBe('01000-000'));
  expect(screen.getByLabelText('Peso (kg)').props.value).toBe('12,345');
  await teclar('Valor do frete (R$)', '4500,00', '4.500,00');
  await teclar('Adiantamento (R$)', '1800', '1.800');
  await apertar('Publicar o Transbordo');
  await apertar('Sim, publicar e terminar a Viagem parada');
  await waitFor(() => expect(enviado('carga.publicar')).toMatchObject({ peso_kg: '12.345', valor: '4500.00', adiantamento: '1800' }));
  expect(enviado('carga.publicar').paradas[1]).toMatchObject({ cep: '01000000', janela_inicio: '2026-12-31 08:00', janela_fim: '2027-01-01 08:00' });
});

it('o Mural filtra pelo valor mínimo digitado com ponto', async () => {
  await abrir('/frete/mural', { 'carga.mural': [] });
  await apertar('Filtros');
  await teclar('Valor mínimo (R$)', '4500', '4.500');
  await apertar('Filtrar');
  await waitFor(() => expect(enviado('carga.mural')).toMatchObject({ valor_minimo: '4500' }));
});

it('na Entidade, o CNPJ aceita letras, e o repasse vai com o ponto do servidor', async () => {
  const nada = { caminhoneiros: null, empresas: null, cargas: null, fretes: null };
  const painel = {
    entidade: 'Entidade A', raiz: true, cnta: false, link: 'https://app.test/x', percentual: 4, teto: 10, recebe: true, cria_abaixo: true, membros: [], empresas: [], motivos: [],
    rede: [{ entidade: 'Entidade B', nivel: 1, percentual: 2.5, recebe: false, termo: false, admin: true, membros: null }], indicadores: { mes: '11/2026', minimo: 5, entidade: nada, abaixo: nada },
  };
  await abrir('/entidade', { 'entidade.minhas': { entidades: ['Entidade A'], convites: [] }, 'entidade.painel': painel, 'entidade.criar_abaixo': painel, 'entidade.definir_percentual': painel });
  await apertar('Criar Entidade abaixo');
  await digitar('CNPJ da Entidade', '12ABC34501DE35', '12.ABC.345/01DE-35');
  await digitar('CPF de quem vai administrar', '52998224725', '529.982.247-25');
  await apertar('Criar e convidar');
  await waitFor(() => expect(enviado('entidade.criar_abaixo')).toMatchObject({ cnpj: '12ABC34501DE35', cpf: '52998224725' }));
  await apertar('Mudar o repasse de Entidade B');
  expect(screen.getByLabelText('Repasse de Entidade B (%)').props.value).toBe('2,5');
  await digitar('Repasse de Entidade B (%)', '3,25', '3,25');
  await apertar('Salvar o repasse de Entidade B');
  await waitFor(() => expect(enviado('entidade.definir_percentual')).toMatchObject({ entidade: 'Entidade B', percentual: '3.25' }));
});
