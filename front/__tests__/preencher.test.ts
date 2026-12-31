// O que chega do CEP só entra no campo que ainda está vazio quando a resposta volta.
import { completar } from '../src/preencher';

jest.mock('../src/api', () => ({ chamar: async () => ({ logradouro: 'Rua do CEP', municipio: 'Goiânia', uf: 'GO' }) }));

it('não apaga o que a pessoa digitou enquanto o CEP era buscado', async () => {
  const achou = await completar('cep', '74000-000', ['logradouro', 'municipio', 'uf']);
  const naHora = { cep: '74000-000', logradouro: 'Rua digitada', numero: '15' };
  expect(achou?.campos(naHora)).toEqual({ ...naHora, municipio: 'Goiânia', uf: 'GO' });
});
