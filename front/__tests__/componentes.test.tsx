import { fireEvent, render, screen } from '@testing-library/react-native';
import { StyleSheet } from 'react-native';

import { Botao, Campo, Escolha, Resumo } from '../src/componentes';

// Os componentes de formulário de todas as telas (src/componentes.tsx).
it('Botao ocupado não age; secundário usa o estilo da tela', async () => {
  const acao = jest.fn();
  const e = StyleSheet.create({ botao: { padding: 1 }, textoBotao: {}, botaoSecundario: { padding: 2 }, textoSecundario: {} });
  const { rerender } = await render(<Botao texto="Entrar" acao={acao} ocupado />);
  await fireEvent.press(screen.getByRole('button', { name: 'Entrar' }));
  expect(acao).not.toHaveBeenCalled();
  await rerender(<Botao e={e} texto="Devolver" acao={acao} secundario />);
  await fireEvent.press(screen.getByRole('button', { name: 'Devolver' }));
  expect(acao).toHaveBeenCalledTimes(1);
  expect(screen.getByRole('button', { name: 'Devolver' })).toHaveStyle({ padding: 2 });
});

it('Escolha marca a opção do valor e devolve o código escolhido', async () => {
  const mudar = jest.fn();
  await render(<Escolha rotulo="Regime" opcoes={{ '1': 'Simples', '3': 'Normal' }} valor="1" mudar={mudar} />);
  expect(screen.getByRole('radio', { name: 'Simples' })).toBeChecked();
  await fireEvent.press(screen.getByRole('radio', { name: 'Normal' }));
  expect(mudar).toHaveBeenCalledWith('3');
});

it('Campo passa as props do TextInput e Resumo mostra rótulo e valor', async () => {
  const mudar = jest.fn();
  await render(
    <>
      <Campo rotulo="CPF" valor={null} mudar={mudar} keyboardType="number-pad" editable={false} />
      <Resumo rotulo="CIOT" valor="123" />
    </>,
  );
  const cpf = screen.getByLabelText('CPF');
  expect(cpf.props.value).toBe('');
  expect(cpf.props.keyboardType).toBe('number-pad');
  expect(cpf.props.editable).toBe(false);
  expect(screen.getByText('CIOT: 123')).toBeTruthy();
});
