import { readdirSync, readFileSync } from 'fs';
import { join } from 'path';

import { emPortugues, porque, recusaDoServidor } from '../src/mensagem';

const NAO_DEU = 'Não deu certo. Tente de novo.';
const doFrappe = (message: string) => ({ _server_messages: JSON.stringify([JSON.stringify({ message })]) });
const arquivos = (pasta: string, fim: RegExp): string[] =>
  readdirSync(pasta, { recursive: true, encoding: 'utf8' }).filter((a) => fim.test(a)).map((a) => join(pasta, a));

it.each([
  'Insufficient Permission for <strong>Nota</strong>', 'Insufficient Permission for Documento da Nota', 'Not permitted', 'Invalid Request',
  'Nota nd2efpk511 not found', 'Mandatory fields required in Nota', "Cannot read properties of undefined (reading 'nota')", 'The operation was aborted.', '', undefined,
])('o texto do Frappe ou do navegador não chega à tela: %s', (texto) => {
  expect(emPortugues(texto)).toBe(NAO_DEU);
  expect(porque(new Error(texto))).toBe(NAO_DEU);
});

it('a recusa do servidor vem de message.erro ou do frappe.throw, sempre em português', () => {
  expect(recusaDoServidor({ message: { erro: 'Código errado.' } }).message).toBe('Código errado.');
  expect(recusaDoServidor(doFrappe('Envie primeiro o seu certificado A1.')).message).toBe('Envie primeiro o seu certificado A1.');
  expect(recusaDoServidor(doFrappe('Insufficient Permission for <strong>Nota</strong>')).message).toBe(NAO_DEU);
  expect(recusaDoServidor({}).message).toBe(NAO_DEU);
});

it('toda recusa escrita no nosso servidor passa', () => {
  const frases = arquivos(join(__dirname, '../../rota'), /\.py$/).filter((a) => !/test/.test(a))
    .flatMap((a) => [...readFileSync(a, 'utf8').matchAll(/(?:frappe\.throw|recusar)\([^"\n]*(?:\n\s*)?_\(\s*"((?:[^"\\]|\\.)+)"/g)].map((m) => m[1]));
  expect(frases.length).toBeGreaterThan(150);
  // "Plano" é título de janela; a outra imita a resposta do Frappe para o registro alheio (isolamento.py) e fica fora da tela.
  expect(frases.filter((f) => emPortugues(f) !== f && !['Plano', '{0} {1} not found'].includes(f))).toEqual([]);
});

it('nenhuma tela mostra error.message sem passar por porque()', () => {
  const direto = arquivos(join(__dirname, '../src'), /\.tsx?$/).filter((a) => !a.endsWith('mensagem.ts') && /\b(as Error\)|e|x|erro|falha)\.message\b/.test(readFileSync(a, 'utf8')));
  expect(direto).toEqual([]);
});
