import { PremiereProTools } from '../../tools/index.js';
import { PremiereProBridge } from '../../bridge/index.js';

jest.mock('../../bridge/index.js');

// ProjectItem.createSubClip(name, startTime, endTime, hasHardBoundaries, takeVideo, takeAudio):
// video comes BEFORE audio. The tool used to pass them the other way round, so
// takeAudio:false produced an audio-only subclip and reported success.
describe('create_subclip stream flags', () => {
  let tools: PremiereProTools;
  let mockBridge: jest.Mocked<PremiereProBridge>;

  const run = async (extra: Record<string, unknown>): Promise<string> => {
    mockBridge.executeScript.mockResolvedValue({ success: true });
    await tools.executeTool('create_subclip', {
      projectItemId: 'item-1',
      name: 'sub',
      startTime: 1,
      endTime: 2,
      ...extra,
    });
    return mockBridge.executeScript.mock.calls[0][0] as string;
  };

  beforeEach(() => {
    mockBridge = new PremiereProBridge() as jest.Mocked<PremiereProBridge>;
    tools = new PremiereProTools(mockBridge);
    jest.clearAllMocks();
  });

  it('takes both streams by default', async () => {
    expect(await run({})).toContain('item.createSubClip("sub", startTicks, endTicks, 0, 1, 1)');
  });

  it('makes a video-only subclip when takeAudio is false', async () => {
    expect(await run({ takeAudio: false })).toContain('item.createSubClip("sub", startTicks, endTicks, 0, 1, 0)');
  });

  it('makes an audio-only subclip when takeVideo is false', async () => {
    expect(await run({ takeVideo: false })).toContain('item.createSubClip("sub", startTicks, endTicks, 0, 0, 1)');
  });
});
