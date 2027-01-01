import { render } from '@testing-library/react-native';

import { passosDa } from '../src/nota/documentos';
import { Situacao } from '../src/nota/situacao';

const nota = (dados: object) => ({ name: 'N', pendencias: [], participantes: [], nfes: [], documentos: [], ...dados }) as any;
const nada = () => undefined as any;

it('Nota feita na NFF: sem documento nem passo, a placa da situação não aparece vazia', async () => {
  const tela = await render(<Situacao nota={nota({ situacao: 'Feita na Nota Fiscal Fácil' })} agir={nada} emitir={nada}>{null}{null}</Situacao>); // a tela passa os botões que não cabem como null
  expect(tela.toJSON()).toBeNull();
});

it('só quem tem MDF-e lê que falta encerrar', () => {
  const cte = { tipo: 'CT-e', situacao: 'Autorizado' };
  const titulos = (documentos: object[]) => passosDa(nota({ situacao: 'Autorizada', documentos })).map((p) => p.titulo);
  expect(titulos([cte])).not.toContain('Encerrar o MDF-e ao descarregar');
  expect(titulos([cte, { tipo: 'MDF-e', situacao: 'Autorizado' }])).toContain('Encerrar o MDF-e ao descarregar');
});
