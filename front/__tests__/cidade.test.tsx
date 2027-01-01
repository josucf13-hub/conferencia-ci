import { readFileSync } from 'node:fs';
import { join } from 'node:path';

import { fireEvent, render, screen } from '@testing-library/react-native';
import { useState } from 'react';
import { Text } from 'react-native';

import { CampoCidade, CampoEstado, Caminho, DIVISAS } from '../src/cidade';
import lista from '../src/municipios.json';

function Tela({ municipio = '', uf = '', erro }: { municipio?: string; uf?: string; erro?: string }) {
  const [d, setD] = useState({ municipio, uf });
  return (
    <>
      <CampoCidade rotulo="Cidade de origem" valor={d.municipio} uf={d.uf} mudar={(municipio, uf) => setD({ municipio, uf })} erro={erro} />
      <Text>{`guardado: ${d.municipio}/${d.uf}`}</Text>
    </>
  );
}
const campo = () => screen.getByLabelText('Cidade de origem');
const digitar = (texto: string) => fireEvent.changeText(campo(), texto);

beforeEach(() => {
  globalThis.fetch = jest.fn(async () => Promise.reject(new Error('sem rede'))) as unknown as typeof fetch;
});
afterEach(() => expect(globalThis.fetch).not.toHaveBeenCalled()); // a lista vai no app: funciona sem internet

it('a lista do app é a do servidor', () => {
  const csv = readFileSync(join(__dirname, '../../rota/nucleo/municipios.csv'), 'utf8').trim().split(/\r?\n/).slice(1).map((l) => l.split(';'));
  const daqui = Object.entries(lista).flatMap(([uf, nomes]) => nomes.split(';').map((nome) => `${uf} ${nome}`));
  expect(daqui.sort()).toEqual(csv.map(([, uf, nome]) => `${uf} ${nome}`).sort());
});

it('nome único: o toque preenche a cidade e o estado, sem perguntar o estado', async () => {
  await render(<Tela />);
  await digitar('ub');
  expect(screen.queryByRole('button')).toBeNull();
  await digitar('uberl');
  expect(screen.getByText('guardado: uberl/')).toBeTruthy();
  await fireEvent.press(screen.getByRole('button', { name: 'Uberlândia (MG)' }));
  expect(screen.getByText('guardado: Uberlândia/MG')).toBeTruthy();
  expect(screen.queryByRole('radio')).toBeNull();
  expect(screen.queryByLabelText('Cidade de origem')).toBeNull(); // deixou de ser campo: agora é a resposta
  expect(screen.getByRole('button', { name: 'Cidade de origem: Uberlândia (MG). Trocar' })).toBeTruthy();
});

it('nome repetido: mostra só os estados que têm a cidade', async () => {
  await render(<Tela />);
  await digitar('bom jesus');
  const estados = screen.getByLabelText('Em qual estado fica Bom Jesus?');
  expect(screen.getAllByRole('radio').map((x) => x.props.accessibilityLabel)).toEqual(['Paraíba', 'Piauí', 'Rio Grande do Norte', 'Rio Grande do Sul', 'Santa Catarina']);
  expect(estados).toBeTruthy();
  await fireEvent.press(screen.getByRole('radio', { name: 'Piauí' }));
  expect(screen.getByText('guardado: Bom Jesus/PI')).toBeTruthy();
  expect(screen.queryByRole('radio')).toBeNull();
});

it('na lista, o nome repetido aparece uma vez só e leva à escolha do estado', async () => {
  await render(<Tela />);
  await digitar('bom jes');
  await fireEvent.press(screen.getByRole('button', { name: 'Bom Jesus, em 5 estados' }));
  expect(screen.getAllByRole('radio')).toHaveLength(5);
});

it('digitou o nome inteiro sem tocar na lista: aceita, sem acento e com a aspa do celular', async () => {
  await render(<Tela />);
  await digitar('goiania');
  expect(screen.getByText('guardado: goiania/GO')).toBeTruthy();
  await fireEvent(campo(), 'blur');
  expect(await screen.findByText('guardado: Goiânia/GO')).toBeTruthy();
  await fireEvent.press(screen.getByRole('button', { name: /Trocar$/ }));
  await digitar('santa barbara d’oeste');
  await fireEvent(campo(), 'blur');
  expect(await screen.findByText("guardado: Santa Bárbara d'Oeste/SP")).toBeTruthy();
});

it('texto que não é cidade não passa, e a lista mostra a mais parecida', async () => {
  await render(<Tela />);
  await digitar('Uberlandya');
  expect(screen.queryByRole('alert')).toBeNull(); // ainda digitando
  await fireEvent(campo(), 'blur');
  expect(await screen.findByRole('alert')).toHaveTextContent('Não achamos esta cidade. Escolha uma da lista.');
  expect(screen.getByText('guardado: Uberlandya/')).toBeTruthy();
  await fireEvent.press(screen.getByRole('button', { name: 'Uberlândia (MG)' }));
  expect(screen.queryByRole('alert')).toBeNull();
});

it('trocar e desistir não apaga a cidade; apagar o texto apaga', async () => {
  await render(<Tela municipio="GOIANIA" uf="GO" />); // como a DANFE escreve
  await fireEvent.press(screen.getByRole('button', { name: 'Cidade de origem: Goiânia (GO). Trocar' }));
  expect(campo().props.value).toBe('');
  await fireEvent(campo(), 'blur');
  expect(await screen.findByRole('button', { name: 'Cidade de origem: Goiânia (GO). Trocar' })).toBeTruthy();
  await fireEvent.press(screen.getByRole('button', { name: /Trocar$/ }));
  await digitar('A');
  await digitar('');
  await fireEvent(campo(), 'blur');
  expect(screen.getByText('guardado: /')).toBeTruthy();
});

it('rascunho antigo, só com a cidade: o nome único já mostra o estado', async () => {
  await render(<Tela municipio="Goiânia" />);
  expect(screen.getByRole('button', { name: 'Cidade de origem: Goiânia (GO). Trocar' })).toBeTruthy();
});

it('campo vazio oferece as cidades que a Nota já tem, sem repetir', async () => {
  const mudar = jest.fn();
  const sugestoes = [{ municipio: 'UBERLANDIA', uf: 'MG', de: 'Destino desta Nota' }, { municipio: 'Uberlândia', uf: 'MG', de: 'Origem desta Nota' }, { municipio: '', uf: '', de: 'Remetente' }];
  await render(<CampoCidade rotulo="Onde parou" mudar={mudar} sugestoes={sugestoes} />);
  await fireEvent.press(screen.getByRole('button', { name: 'Uberlândia (MG)' }));
  expect(mudar).toHaveBeenCalledWith('Uberlândia', 'MG');
});

it('o erro do servidor abre o campo', async () => {
  await render(<Tela municipio="Goiânia" uf="GO" erro="Falta a cidade." />);
  expect(campo().props['aria-invalid']).toBe(true);
});

it('estado: a lista só abre no toque, e fecha com o escolhido à vista e o trocar', async () => {
  const Uf = () => {
    const [uf, setUf] = useState('');
    return <CampoEstado rotulo="Estado da placa" valor={uf} mudar={setUf} />;
  };
  await render(<Uf />);
  expect(screen.queryByRole('radio')).toBeNull();
  await fireEvent.press(screen.getByRole('button', { name: 'Estado da placa: escolher' }));
  expect(screen.getAllByRole('radio')).toHaveLength(27);
  await fireEvent.press(screen.getByRole('radio', { name: 'Goiás' }));
  expect(screen.queryByRole('radio')).toBeNull();
  await fireEvent.press(screen.getByRole('button', { name: 'Estado da placa: Goiás (GO). Trocar' }));
  expect(screen.getByRole('radio', { name: 'Goiás' })).toBeChecked();
});

it('caminho: só oferece o vizinho do último estado, até chegar ao destino', async () => {
  const mudou = jest.fn();
  const Rota = ({ inicio }: { inicio: string }) => {
    const [v, setV] = useState(inicio);
    return <Caminho origem="GO" destino="SP" valor={v} mudar={(x) => (mudou(x), setV(x))} />;
  };
  const oferecidos = () => screen.queryAllByRole('radio').map((x) => x.props.accessibilityLabel);
  await render(<Rota inicio="MG" />); // como o servidor sugere
  expect(screen.getByText('GO, MG, SP')).toBeTruthy();
  expect(oferecidos()).toEqual([]);
  await fireEvent.press(screen.getByRole('button', { name: 'Mudar o caminho' }));
  expect(oferecidos()).toEqual(['Bahia', 'Distrito Federal', 'Mato Grosso', 'Mato Grosso do Sul', 'Minas Gerais', 'Tocantins']);
  await fireEvent.press(screen.getByRole('radio', { name: 'Minas Gerais' }));
  await fireEvent.press(screen.getByRole('radio', { name: 'Rio de Janeiro' }));
  expect(mudou).toHaveBeenLastCalledWith('MG, RJ');
  expect(oferecidos()).toEqual(['Espírito Santo', 'São Paulo']); // nunca volta por onde já passou
  await fireEvent.press(screen.getByRole('radio', { name: 'São Paulo' }));
  expect(screen.getByText('GO, MG, RJ, SP')).toBeTruthy();
  expect(oferecidos()).toEqual([]);
});

it('caminho em branco: não pergunta, porque o servidor põe o mais curto; com a recusa, pergunta', async () => {
  const { rerender } = await render(<Caminho origem="GO" destino="RJ" valor="" mudar={jest.fn()} />);
  expect(screen.queryByRole('radio')).toBeNull();
  expect(screen.getByText('De GO a RJ, pelo caminho com menos estados. O app preenche quando você conferir.')).toBeTruthy();
  await rerender(<Caminho origem="GO" destino="RJ" valor="" mudar={jest.fn()} erro="Falta este dado." />);
  expect(screen.getAllByRole('radio').length).toBeGreaterThan(1);
});

it('as divisas são as do servidor', () => {
  const py = readFileSync(join(__dirname, '../../rota/emissor/dfe.py'), 'utf8');
  const bloco = py.slice(py.indexOf('_DIVISAS = {'), py.indexOf('DIVISAS = {uf:'));
  expect(DIVISAS).toEqual(Object.fromEntries([...bloco.matchAll(/"([A-Z]{2})": "([A-Z ]+)"/g)].map((m) => [m[1], m[2]])));
});
