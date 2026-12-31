// Conserta a busca do começo do código de barras no @zxing/library 0.23.0 (a última versão). O original encurta a
// lista de contagens (`counters.slice(2)`) e só acha o código se nada escuro vier antes dele na linha; na DANFE sempre
// vem a borda do quadro. Medido em 48 fotos fictícias da folha inteira: de 0 para 15 chaves lidas, nenhuma errada.
// Quando a biblioteca corrigir, apagar este arquivo: o teste da borda em danfe.test.ts diz se já dá.
import { type BitArray, Code128Reader, NotFoundException } from '@zxing/library';

type Interno = {
  findStartPattern: (linha: BitArray) => Int32Array;
  patternMatchVariance: (contagens: Int32Array, padrao: Int32Array, maximo: number) => number;
  CODE_PATTERNS: Int32Array[];
  MAX_AVG_VARIANCE: number;
  MAX_INDIVIDUAL_VARIANCE: number;
};
const leitor = Code128Reader as unknown as Interno;
const COMECOS = [103, 104, 105]; // os três códigos de início do Code 128: A, B e C

leitor.findStartPattern = (linha) => {
  let contagens = [0, 0, 0, 0, 0, 0]; // larguras de três barras e três espaços seguidos
  let posicao = 0;
  let inicio = linha.getNextSet(0);
  let espaco = false;
  for (let i = inicio; i < linha.getSize(); i++) {
    if (linha.get(i) !== espaco) {
      contagens[posicao]++;
      continue;
    }
    if (posicao < 5) posicao++;
    else {
      const notas = COMECOS.map((c) => leitor.patternMatchVariance(Int32Array.from(contagens), leitor.CODE_PATTERNS[c], leitor.MAX_INDIVIDUAL_VARIANCE));
      const melhor = Math.min(...notas);
      const margem = Math.max(0, Math.trunc(inicio - (i - inicio) / 2)); // o branco antes do código
      if (melhor < leitor.MAX_AVG_VARIANCE && linha.isRange(margem, inicio, false)) return Int32Array.from([inicio, i, COMECOS[notas.indexOf(melhor)]]);
      inicio += contagens[0] + contagens[1];
      contagens = [...contagens.slice(2), 0, 0];
      posicao = 4;
    }
    contagens[posicao] = 1;
    espaco = !espaco;
  }
  throw new NotFoundException();
};
