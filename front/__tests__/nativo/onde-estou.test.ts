import { lerPosicao, ondeEstou } from '../../src/onde-estou';

const mockExpo = { pedir: jest.fn(), posicao: jest.fn() };
jest.mock('expo-location', () => ({
  Accuracy: { Highest: 5 },
  requestForegroundPermissionsAsync: () => mockExpo.pedir(),
  getCurrentPositionAsync: (o: unknown) => mockExpo.posicao(o),
}));

// No app instalado, "Usar onde estou" (#94b) pede a localização só na hora do toque, e só com o app aberto.
it('com a permissão, devolve a posição de agora com a maior precisão', async () => {
  mockExpo.pedir.mockResolvedValue({ granted: true });
  mockExpo.posicao.mockResolvedValue({ coords: { latitude: -16.7, longitude: -49.3, accuracy: 8 } });
  await expect(ondeEstou()).resolves.toEqual({ latitude: -16.7, longitude: -49.3 });
  expect(mockExpo.posicao).toHaveBeenCalledWith({ accuracy: 5 });
});

it('negada, GPS desligado ou localização aproximada: diz o que fazer', async () => {
  mockExpo.pedir.mockResolvedValue({ granted: false });
  await expect(ondeEstou()).rejects.toThrow(/não deixou ver a localização/);
  mockExpo.pedir.mockResolvedValue({ granted: true });
  mockExpo.posicao.mockRejectedValue(new Error('Location services are disabled'));
  await expect(ondeEstou()).rejects.toThrow(/não soube dizer onde você está/);
  mockExpo.posicao.mockResolvedValue({ coords: { latitude: -16.7, longitude: -49.3, accuracy: 2000 } });
  await expect(ondeEstou()).rejects.toThrow(/não soube dizer onde você está/);
});

// Cheguei e Liberado (#100): o servidor precisa do erro, da velocidade e de saber se a posição é de mentira.
it('a leitura crua traz a velocidade e a marca de localização simulada do Android', async () => {
  mockExpo.pedir.mockResolvedValue({ granted: true });
  mockExpo.posicao.mockResolvedValue({ coords: { latitude: -16.7, longitude: -49.3, accuracy: 2000, speed: 3 }, mocked: true });
  await expect(lerPosicao()).resolves.toEqual({ latitude: -16.7, longitude: -49.3, accuracy: 2000, velocidade: 3, simulada: true });
});
