// A foto do documento do caminhão (CRLV-e), pelo mesmo caminho da foto da DANFE. O servidor apaga o arquivo depois de ler.
import type { Foto } from './arquivo';
import { esperarLeitura, subirFoto } from './danfe';
import { prepararFoto } from './imagem';

export type Caminhao = Partial<Record<'placa' | 'uf' | 'tipo' | 'tp_rod' | 'tp_car' | 'eixos', string | number | null>>;

export async function lerCaminhao(original: Foto): Promise<{ veiculo: Caminhao; aviso?: string }> {
  let pronta = original;
  if (original.corpo instanceof Blob && original.tipo !== 'application/pdf') {
    const { corpo } = await prepararFoto(original.corpo);
    pronta = { tipo: corpo.type, corpo };
  }
  const foto = await subirFoto(pronta);
  if (!foto) throw new Error('A foto não subiu. Tente de novo ou preencha à mão.');
  return esperarLeitura('rota.emissor.crlv', { foto });
}
