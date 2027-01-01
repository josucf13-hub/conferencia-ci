// O que chega do CEP só entra no campo que ainda está vazio quando a resposta volta, e o cadastro público só avisa.
import { completar, conferirParte } from '../src/preencher';

const RECEITA = { nome: 'MERCADO BOM PRECO LTDA', municipio: 'Goiânia', uf: 'GO' };
const mockChamar = jest.fn(async (url: string): Promise<object> => (url.includes('.cnpj?') ? RECEITA : { logradouro: 'Rua do CEP', municipio: 'Goiânia', uf: 'GO' }));
jest.mock('../src/api', () => ({ chamar: (url: string) => mockChamar(url) }));
beforeEach(() => mockChamar.mockClear());

it('não apaga o que a pessoa digitou enquanto o CEP era buscado', async () => {
  const achou = await completar('cep', '74000-000', ['logradouro', 'municipio', 'uf']);
  const naHora = { cep: '74000-000', logradouro: 'Rua digitada', numero: '15' };
  expect(achou?.campos(naHora)).toEqual({ ...naHora, municipio: 'Goiânia', uf: 'GO' });
});

const folha = { documento: '44.555.666/0001-81', nome: 'Mercado Bom Preço S/A', municipio: 'GOIANIA', uf: 'GO', cep: '74000000' };

it('a empresa e a cidade que batem não dão aviso, mesmo com acento, abreviação ou uma palavra lida errada', async () => {
  expect(await conferirParte('Destinatário', folha)).toEqual([]);
  expect(await conferirParte('Destinatário', { ...folha, nome: 'MERCADO BOM PREGO' })).toEqual([]);
});

it('nome e cidade diferentes do cadastro viram aviso, sem trocar o que veio da folha', async () => {
  const antes = { ...folha, nome: 'TRANSPORTES SILVA', municipio: 'Anápolis' };
  const avisos = await conferirParte('Destinatário', antes);
  expect(avisos).toEqual([
    'Destinatário: Na Receita, o CNPJ é de MERCADO BOM PRECO LTDA. Na DANFE está TRANSPORTES SILVA.',
    'Destinatário: Na Receita, o endereço é em Goiânia (GO). Ficou o da DANFE, em Anápolis (GO), que pode ser o local da entrega ou da coleta.',
    'Destinatário: O CEP é de Goiânia (GO). Na DANFE está Anápolis (GO).',
  ]);
  expect(antes.municipio).toBe('Anápolis');
});

it('o CPF não sai do aparelho, e sem resposta não há aviso', async () => {
  await conferirParte('Remetente', { documento: '111.444.777-35', nome: 'JOSE' });
  expect(mockChamar).not.toHaveBeenCalled();
  mockChamar.mockRejectedValue(new Error('fora do ar'));
  expect(await conferirParte('Remetente', { ...folha, nome: 'OUTRO' })).toEqual([]);
});
