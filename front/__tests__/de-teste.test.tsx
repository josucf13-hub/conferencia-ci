import { render, screen } from '@testing-library/react-native';

import { SeloDeTeste } from '../src/de-teste';

const teste = { situacao: 'Atraso com Estadia', longe: 'É normal o aviso de longe.', averbacao: '900000000012', equipe: 'Uma pessoa decide.' };

it('diz a situação sempre, a distância só antes do Cheguei e a averbação só na Viagem', async () => {
  await render(<SeloDeTeste teste={teste} />);
  expect(screen.getByText(/Empresa de teste: Atraso com Estadia\. Uma pessoa decide\./)).toBeTruthy();
  expect(screen.queryByText(/averbação/)).toBeNull();
  await screen.rerender(<SeloDeTeste teste={teste} viagem={{ chegou: false }} />);
  expect(screen.getByText(/normal o aviso de longe.*averbação para usar na Nota: 900000000012/)).toBeTruthy();
  await screen.rerender(<SeloDeTeste teste={teste} viagem={{ chegou: true }} />);
  expect(screen.queryByText(/longe/)).toBeNull();
});

it('fora do site de teste não mostra nada', async () => {
  await render(<SeloDeTeste teste={null} />);
  expect(screen.toJSON()).toBeNull();
});
