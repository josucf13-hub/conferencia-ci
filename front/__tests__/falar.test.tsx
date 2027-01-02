import { act, fireEvent, render, screen } from '@testing-library/react-native';
import { stop } from 'expo-speech';
import { StyleSheet } from 'react-native';

import { Falar } from '../src/falar';

jest.mock('expo-speech', () => ({ stop: jest.fn(async () => undefined), speak: jest.fn() }));

// O navegador é a fronteira: eventos e nomes de erro como na documentação da Web Speech API (MDN).
type Falso = { lang: string; processLocally?: boolean; onstart: () => void; onresult: (e: object) => void; onerror: (e: object) => void; onend: () => void; start: jest.Mock; stop: jest.Mock; abort: jest.Mock };
let motor: Falso;
function navegador(disponivel?: string) {
  class Motor {
    start = jest.fn();
    stop = jest.fn();
    abort = jest.fn();
    constructor() {
      motor = this as unknown as Falso;
    }
    static available = disponivel ? async () => disponivel : undefined;
  }
  Object.assign(globalThis, { webkitSpeechRecognition: Motor });
}
afterEach(() => void delete (globalThis as { webkitSpeechRecognition?: unknown }).webkitSpeechRecognition);

const TECLADO = 'Para falar, toque no microfone do teclado.';
const AVISO = /pode passar pelo serviço do celular ou do navegador/;
const tocar = (name: string) => fireEvent.press(screen.getByRole('button', { name }));

it('sem o recurso no navegador, indica o microfone do teclado', async () => {
  await render(<Falar aoOuvir={jest.fn()} />);
  expect(screen.getByText(TECLADO)).toBeTruthy();
  expect(screen.queryByRole('button')).toBeNull();
});

it('fala em português, cala o Ouvir, mostra Ouvindo e entrega a frase', async () => {
  navegador();
  const aoOuvir = jest.fn();
  await render(<Falar aoOuvir={aoOuvir} />);
  expect(screen.getByText(AVISO)).toBeTruthy(); // antes do primeiro uso
  await tocar('Falar');
  expect(stop).toHaveBeenCalled();
  expect(motor.lang).toBe('pt-BR');
  expect(motor.processLocally).toBeUndefined();
  await act(async () => motor.onstart());
  expect(screen.getByText('Ouvindo. Pode falar.')).toBeTruthy();
  await tocar('Parar');
  expect(motor.stop).toHaveBeenCalled();
  await act(async () => (motor.onresult({ results: [[{ transcript: ' a nota travou ' }]] }), motor.onend()));
  expect(aoOuvir.mock.calls).toEqual([['a nota travou']]);
  expect(screen.getByRole('button', { name: 'Falar' })).toBeTruthy();
});

it.each([['available', true], ['downloadable', undefined]])('português %s no aparelho: processLocally %s', async (resposta, local) => {
  navegador(resposta);
  await render(<Falar aoOuvir={jest.fn()} />);
  await tocar('Falar');
  await act(async () => undefined);
  expect(motor.processLocally).toBe(local);
  expect(motor.start).toHaveBeenCalled();
});

it.each([
  ['no-speech', /Não ouvimos nada/],
  ['not-allowed', /O microfone está bloqueado/],
  ['audio-capture', /Não achamos o microfone/],
])('erro %s tem mensagem, e dá para tentar de novo', async (error, mensagem) => {
  navegador();
  await render(<Falar aoOuvir={jest.fn()} />);
  await tocar('Falar');
  await act(async () => (motor.onstart(), motor.onerror({ error }), motor.onend()));
  expect(screen.getByText(mensagem)).toBeTruthy();
  expect(screen.getByRole('button', { name: 'Falar' })).toBeTruthy();
});

it.each([
  ['o serviço recusa', () => (motor.onerror({ error: 'service-not-allowed' }), motor.onend())],
  ['o microfone nunca abre', () => motor.onend()],
])('quando %s, volta para o microfone do teclado', async (_caso, falhar) => {
  navegador();
  await render(<Falar aoOuvir={jest.fn()} />);
  await tocar('Falar');
  await act(async () => falhar());
  expect(screen.getByText(TECLADO)).toBeTruthy();
});

it('ao enviar o texto, para de ouvir', async () => {
  navegador();
  const { rerender } = await render(<Falar aoOuvir={jest.fn()} />);
  await tocar('Falar');
  await rerender(<Falar aoOuvir={jest.fn()} parado />);
  expect(motor.abort).toHaveBeenCalled();
});

it('com texto na caixa, o microfone fica transparente, e ouvindo também não tapa o texto', async () => {
  navegador();
  const estilo = (name: string) => StyleSheet.flatten(screen.getByRole('button', { name }).props.style);
  const { rerender } = await render(<Falar aoOuvir={jest.fn()} />);
  expect(estilo('Falar').opacity).toBeUndefined();
  await rerender(<Falar aoOuvir={jest.fn()} temTexto />);
  expect(estilo('Falar')).toMatchObject({ backgroundColor: 'transparent', opacity: 0.45 });
  await tocar('Falar');
  expect(estilo('Parar').backgroundColor).toBe('transparent');
  expect(estilo('Parar').opacity).toBeUndefined();
});
