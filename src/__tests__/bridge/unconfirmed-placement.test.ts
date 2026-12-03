/**
 * Destructive fallbacks that acted on an object the code could not identify.
 *
 * Both defects below are present in upstream main and were not introduced by any
 * of the fix work — they were found by an independent audit that executed the
 * generated scripts against a mock host.
 *
 * add_to_timeline: when the identity check could not find the clip it had just
 * placed, it fell back to `track.clips[numItems - 1]` — whatever happened to be
 * last on the track. It then reported that clip's id, name and times back as the
 * placement, AND used its start time to drive the linkAudio=false sweep, which
 * removes audio clips matching that time. So a placement that did nothing could
 * delete an unrelated audio clip and report success. Demonstrated on a mock host:
 * asked to place at t=30, placed nothing, reported a pre-existing clip at t=0, and
 * removed a voiceover from A1.
 *
 * create_bin / import_folder: a parentBinName that did not resolve fell through to
 * the project root, so the bin or import landed somewhere the caller never asked
 * for while the response echoed the parent name back as though it had been used.
 */

import { PremiereProBridge } from '../../bridge/index.js';
import { PremiereProTools } from '../../tools/index.js';
import { promises as fs } from 'fs';

jest.mock('fs', () => ({
  promises: {
    mkdir: jest.fn(), access: jest.fn(), readdir: jest.fn(),
    writeFile: jest.fn(), readFile: jest.fn(), unlink: jest.fn(),
    rename: jest.fn(), rm: jest.fn(),
  }
}));
jest.mock('node:crypto', () => ({ randomUUID: jest.fn(() => 'test-uuid-1234') }));

/**
 * The whole script a bridge call emits, prelude included, read back out of the
 * command file it would have written.
 *
 * Self-contained on purpose — it configures the fs mock itself rather than leaning
 * on a describe's beforeEach, so a beforeAll in any block can call it. (Jest runs
 * every beforeAll before any beforeEach, so leaning on one would read an
 * unconfigured mock.)
 */
const emitBridgeScript = async (
  call: (bridge: PremiereProBridge) => Promise<unknown>,
): Promise<string> => {
  const m = fs as jest.Mocked<typeof fs>;
  m.mkdir.mockResolvedValue(undefined as never);
  m.access.mockRejectedValue(new Error('Not found'));
  m.writeFile.mockResolvedValue(undefined as never);
  m.unlink.mockResolvedValue(undefined as never);
  m.rename.mockResolvedValue(undefined as never);
  m.readFile.mockResolvedValue(JSON.stringify({ result: { ok: true } }) as never);
  m.writeFile.mockClear();
  const previousTempDir = process.env.PREMIERE_TEMP_DIR;
  process.env.PREMIERE_TEMP_DIR = '/tmp/premiere-mcp-bridge-test';
  try {
    const bridge = new PremiereProBridge();
    await bridge.initialize();
    await call(bridge);
    const written = m.writeFile.mock.calls
      .filter(([, payload]) => typeof payload === 'string' && payload.includes('"script"'))
      .pop();
    expect(written).toBeDefined();
    return JSON.parse(written![1] as string).script as string;
  } finally {
    if (previousTempDir === undefined) delete process.env.PREMIERE_TEMP_DIR;
    else process.env.PREMIERE_TEMP_DIR = previousTempDir;
  }
};

const emitAddToTimeline = (
  ...args: Parameters<PremiereProBridge['addToTimeline']>
): Promise<string> => emitBridgeScript(bridge => bridge.addToTimeline(...args));

const emitAddToTimelineBatch = (
  ...args: Parameters<PremiereProBridge['addToTimelineBatch']>
): Promise<string> => emitBridgeScript(bridge => bridge.addToTimelineBatch(...args));

describe('placement that cannot be confirmed', () => {
  const mockFs = fs as jest.Mocked<typeof fs>;
  // Written straight to the polled name here. Publishing via a scratch file and
  // a rename is a separate change to the transport and is not part of this one.
  const commandPath = '/tmp/premiere-mcp-bridge-test/command-test-uuid-1234.json';

  beforeEach(() => {
    jest.clearAllMocks();
    process.env.PREMIERE_TEMP_DIR = '/tmp/premiere-mcp-bridge-test';
    mockFs.mkdir.mockResolvedValue(undefined);
    mockFs.access.mockRejectedValue(new Error('Not found'));
    mockFs.writeFile.mockResolvedValue(undefined);
    mockFs.unlink.mockResolvedValue(undefined);
    mockFs.readFile.mockResolvedValue(JSON.stringify({ result: { ok: true } }));
  });
  afterEach(() => { delete process.env.PREMIERE_TEMP_DIR; });

  const emitted = async (): Promise<string> => {
    const bridge = new PremiereProBridge();
    await bridge.initialize();
    await bridge.addToTimeline('seq', 'item', 0, 30, false);
    const call = mockFs.writeFile.mock.calls.find(
      ([, payload]) => typeof payload === 'string' && payload.includes('"script"'),
    );
    return JSON.parse(call![1] as string).script as string;
  };

  it('never guesses at the last clip on the track', async () => {
    const script = await emitted();

    // The specific expression that made an unconfirmed placement destructive.
    expect(script).not.toContain('track.clips[track.clips.numItems - 1]');
  });

  it('fails instead of reporting a clip it did not place', async () => {
    const script = await emitted();

    expect(script).toContain('Placement could not be confirmed');
    expect(script).toContain('no linked audio was removed');
    // Asserting the message alone passes even with the fallback restored, since
    // the guard still exists below it and simply never runs. Pin the absence of
    // any assignment to placedClip after the identity search.
    expect(script).not.toMatch(/placedClip\s*=\s*track\.clips\[/);
  });

  it('reaches the audio sweep only through a confirmed clip', async () => {
    // The sweep keys off placedClip.start.seconds, so it must be unreachable
    // whenever placedClip could not be identified.
    const script = await emitted();
    const guard = script.indexOf('Placement could not be confirmed');
    // The sweep itself, not `var unlinkedAudioRemoved = 0`. That declaration sits
    // ABOVE the guard on purpose, because the audio-retry condition reads it to
    // refuse a retry once any removal has happened.
    const sweep = script.indexOf('unlinkedAudioRemoved++');

    expect(guard).toBeGreaterThan(-1);
    expect(sweep).toBeGreaterThan(guard);
    // Ordering alone is not enough: with the fallback restored the guard still
    // precedes the sweep and simply never fires.
    expect(script).not.toMatch(/placedClip\s*=\s*track\.clips\[/);
  });


  describe('insertMode', () => {
    /**
     * The tool accepted insertMode, echoed it back in every response, and never
     * passed it on: placement was unconditionally track.overwriteClip(). A caller
     * asking to insert-and-shift had existing footage destroyed and was told the
     * opposite. Both methods exist on video and audio tracks in 26.0.2.
     */
    const scriptFor = async (mode?: string): Promise<string> => {
      mockFs.readFile.mockResolvedValue(JSON.stringify({ result: { ok: true } }));
      const bridge = new PremiereProBridge();
      await bridge.initialize();
      await bridge.addToTimeline('seq', 'item', 0, 1, true, undefined, undefined, mode);
      const call = mockFs.writeFile.mock.calls.find(
      ([, payload]) => typeof payload === 'string' && payload.includes('"script"'),
    );
      return JSON.parse(call![1] as string).script as string;
    };

    it('inserts when asked to insert', async () => {
      const script = await scriptFor('insert');

      expect(script).toContain('targetTrack.insertClip(projectItem,');
      expect(script).toContain('var requestedInsert = true;');
    });

    it('overwrites by default', async () => {
      const script = await scriptFor();

      expect(script).toContain('targetTrack.overwriteClip(projectItem,');
      expect(script).toContain('var requestedInsert = false;');
    });

    it('refuses rather than falling back to the destructive method', async () => {
      // Falling back to overwrite when insertClip is missing would delete the
      // footage the caller was trying to shift.
      const script = await scriptFor('insert');

      expect(script).toContain('typeof track.insertClip !== "function"');
      expect(script).toContain('Refusing rather than overwriting');
    });

    it('reports the mode actually used, not the mode requested', async () => {
      const script = await scriptFor('insert');

      expect(script).toContain('insertMode: "insert"');
    });
  });
});

describe('bins that do not resolve', () => {
  let tools: PremiereProTools;
  let bridge: { executeScript: jest.Mock };

  beforeEach(() => {
    bridge = { executeScript: jest.fn().mockResolvedValue({ success: true }) };
    tools = new PremiereProTools(bridge as any);
  });

  it('create_bin refuses a parent it cannot find', async () => {
    await tools.executeTool('create_bin', { name: 'B-Roll', parentBinName: 'Nope' });
    const script = bridge.executeScript.mock.calls[0][0] as string;

    expect(script).toContain('Parent bin not found');
    expect(script).not.toContain('|| app.project.rootItem;');
  });

  it('create_bin still allows an explicit root-level bin', async () => {
    await tools.executeTool('create_bin', { name: 'B-Roll' });
    const script = bridge.executeScript.mock.calls[0][0] as string;

    // With no parent named, the root default is correct and must survive.
    expect(script).toContain('var parentBin = app.project.rootItem;');
    expect(script).not.toContain('Parent bin not found');
  });

  it('import_folder refuses a destination it cannot find', async () => {
    await tools.executeTool('import_folder', { folderPath: '/tmp/x', binName: 'Nope' });
    const script = bridge.executeScript.mock.calls[0][0] as string;

    expect(script).toContain('Destination bin not found');
    expect(script).not.toContain('|| app.project.rootItem;');
  });
});

describe('the tool layer, not just the bridge', () => {
  /**
   * The insertMode tests above call bridge.addToTimeline directly, which is why a
   * tool layer that never forwarded the argument stayed invisible: the bridge did
   * the right thing with a value it was never given.
   */
  it('forwards insertMode from the tool to the bridge', async () => {
    let received: unknown = 'NOT PASSED';
    const fake = {
      addToTimeline: async (...args: unknown[]) => { received = args[7]; return { success: true }; },
      executeScript: async () => ({ success: true }),
    };
    const tools = new PremiereProTools(fake as never);

    await tools.executeTool('add_to_timeline', {
      sequenceId: 'S', projectItemId: 'P', trackIndex: 0, time: 1, insertMode: 'insert',
    });

    expect(received).toBe('insert');
  });

  it('does not report a mode the bridge was never told about', async () => {
    let received: unknown = 'NOT PASSED';
    const fake = {
      addToTimeline: async (...args: unknown[]) => { received = args[7]; return { success: true }; },
      executeScript: async () => ({ success: true }),
    };
    const tools = new PremiereProTools(fake as never);

    const result = await tools.executeTool('add_to_timeline', {
      sequenceId: 'S', projectItemId: 'P', trackIndex: 0, time: 1, insertMode: 'insert',
    });

    // Echoing insert while the bridge overwrites is the defect itself.
    expect(result.insertMode).toBe(received);
  });
});

describe('bins are resolved by walking, not by string key', () => {
  /**
   * ProjectItemCollection is index-only: children["Name"] returns undefined even
   * when a child of that name exists, verified against 26.0.2. Resolving that way
   * means a named parent never matches, so failing on a falsy result would turn
   * "created in the wrong place" into "never created at all".
   */
  let tools: PremiereProTools;
  let bridge: { executeScript: jest.Mock };

  beforeEach(() => {
    bridge = { executeScript: jest.fn().mockResolvedValue({ success: true }) };
    tools = new PremiereProTools(bridge as never);
  });

  it.each(['create_bin', 'import_folder'])('%s walks children by name', async (tool) => {
    const args = tool === 'create_bin'
      ? { name: 'B-Roll', parentBinName: 'Footage' }
      : { folderPath: '/tmp/x', binName: 'Footage' };

    await tools.executeTool(tool, args);
    const script = bridge.executeScript.mock.calls[0][0] as string;

    expect(script).toContain('__binByName(');
    // Assert on the EMITTED script, not the template. `${JSON.stringify(` never
    // survives emission, so a not.toContain on it can never fail -- the same
    // source-versus-emitted confusion this change exists to fix.
    expect(script).not.toContain('children["Footage"]');
    expect(script).toContain('__binByName(app.project.rootItem, "Footage")');
  });
});

describe('duplicate_sequence', () => {
  let tools: PremiereProTools;
  let bridge: { executeScript: jest.Mock };

  beforeEach(() => {
    bridge = { executeScript: jest.fn().mockResolvedValue({ success: true }) };
    tools = new PremiereProTools(bridge as never);
  });

  const scriptFor = async (args: Record<string, unknown>): Promise<string> => {
    await tools.executeTool('duplicate_sequence', args);
    return bridge.executeScript.mock.calls[0][0] as string;
  };

  it('will not mistake the open timeline for the copy', async () => {
    // clone() returns the clone's ProjectItem on current builds, so the code falls
    // back to the active sequence when it cannot resolve a Sequence. Taken
    // unconditionally that hands back the user's own timeline, which is then renamed
    // and, with clearContents, emptied -- and reported as success.
    const script = await scriptFor({ sequenceId: 'seq', newName: 'copy', clearContents: true });

    expect(script).toContain('var priorActiveId = null;');
    expect(script).toContain('activeCandidateId !== String(originalSeq.sequenceID)');
    expect(script).toContain('activeCandidateId !== priorActiveId');
  });

  it('refuses to clear anything when the copy cannot be identified', async () => {
    const script = await scriptFor({ sequenceId: 'seq', newName: 'copy', clearContents: true });

    expect(script).toContain('Nothing was cleared.');
    expect(script).toContain('cleared: false');
  });

  it('captures the prior active sequence before cloning, not after', async () => {
    // Reading it after clone() would record the clone itself, and the guard would
    // then accept the clone as proof that it is not the user's timeline.
    const script = await scriptFor({ sequenceId: 'seq', newName: 'copy' });
    const captured = script.indexOf('priorActiveId = app.project.activeSequence');
    const cloned = script.indexOf('originalSeq.clone()');

    expect(captured).toBeGreaterThan(-1);
    expect(cloned).toBeGreaterThan(captured);
  });
});

/**
 * Track routing for audio-only media.
 *
 * add_to_timeline decided video-vs-audio track by matching the media path against
 * a list of audio file extensions. Crunchyroll dub stems ship as audio-only
 * QuickTime .mov (PCM 24-bit 48k, one per language), which does not match, so the
 * item was placed on sequence.videoTracks: overwriteClip quietly did nothing,
 * nothing could be confirmed, and the tool returned "Placement could not be
 * confirmed" with trackKind "video". Hit live on a real job, 2026-12-02.
 *
 * The metadata strings below are the ones measured on a live Premiere 26.0.0 for
 * three real project items. ProjectItem.hasVideo / hasAudio do not exist on that
 * build (both typeof "undefined"), which is why the decision is made from
 * getProjectMetadata() instead.
 */
describe('audio-only media reaches an audio track', () => {
  const XMP_HEAD =
    '<?xpacket begin="" id="W5M0MpCehiHzreSzNTczkc9d"?>' +
    '<x:xmpmeta xmlns:x="adobe:ns:meta/"><rdf:RDF xmlns:rdf="http://www.w3.org/1999/02/22-rdf-syntax-ns#">' +
    '<rdf:Description xmlns:premierePrivateProjectMetaData="http://ns.adobe.com/premierePrivateProjectMetaData/1.0/">';
  const XMP_TAIL = '</rdf:Description></rdf:RDF></x:xmpmeta><?xpacket end="w"?>';
  const field = (name: string, value: string): string =>
    `<premierePrivateProjectMetaData:Column.Intrinsic.${name}>${value}</premierePrivateProjectMetaData:Column.Intrinsic.${name}>`;
  const xmp = (...fields: string[]): string => XMP_HEAD + fields.join('') + XMP_TAIL;

  // Exactly as read off three real project items on 26.0.0.
  const AUDIO_ONLY_MOV_XMP = xmp(
    field('MediaType', 'Audio'),
    field('AudioInfo', '48000 Hz - 24-bit - Stereo'),
  );
  const VIDEO_MP4_XMP = xmp(
    field('MediaType', 'Movie'),
    field('VideoInfo', '1920 x 1080 (1.0)'),
    field('AudioInfo', '48000 Hz - 32-bit floating point - Stereo'),
  );
  const STILL_PNG_XMP = xmp(
    field('MediaType', 'Still Image'),
    field('VideoInfo', '1920 x 1080 (1.0), Straight Alpha'),
  );

  /**
   * The prelude's own routing helpers, lifted out of the emitted script and
   * compiled on their own.
   *
   * Deliberately NOT by running the whole prelude: it reassigns JSON.stringify and
   * JSON.parse, which in a Node sandbox are the process-wide globals every other
   * test depends on. The slice below is pure function declarations with no host
   * dependencies, so compiling it in isolation is safe and still tests the real
   * code rather than a restatement of it.
   */
  interface Routing { audioOnly: boolean; source: string }
  const preludeRouting = (fullScript: string) => {
    const start = fullScript.indexOf('function __intrinsicMetaField(');
    const end = fullScript.indexOf('function __foldName(');
    expect(start).toBeGreaterThan(-1);
    expect(end).toBeGreaterThan(start);
    return new Function(
      `${fullScript.slice(start, end)}
       return { metaField: __intrinsicMetaField, routing: __audioOnlyRouting };`,
    )() as {
      metaField: (item: unknown, field: string) => string;
      routing: (item: unknown) => Routing;
    };
  };

  const itemWith = (metadata: string | (() => never), mediaPath: string) => ({
    nodeId: 'item-1',
    name: 'DBS_E2_esLA_DUB.mov',
    getMediaPath: () => mediaPath,
    getProjectMetadata: typeof metadata === 'function' ? metadata : () => metadata,
  });

  // --- the real prelude helpers, on their own -----------------------------

  describe('__intrinsicMetaField', () => {
    let helpers: ReturnType<typeof preludeRouting>;

    beforeAll(async () => {
      helpers = preludeRouting(await emitAddToTimeline('seq', 'item', 0, 30, false));
    });

    it('reads an element-form field', () => {
      expect(helpers.metaField(itemWith(VIDEO_MP4_XMP, '/x/a.mp4'), 'VideoInfo')).toBe('1920 x 1080 (1.0)');
      expect(helpers.metaField(itemWith(AUDIO_ONLY_MOV_XMP, '/x/a.mov'), 'AudioInfo')).toBe('48000 Hz - 24-bit - Stereo');
    });

    it('returns empty for a field the item does not carry', () => {
      expect(helpers.metaField(itemWith(AUDIO_ONLY_MOV_XMP, '/x/a.mov'), 'VideoInfo')).toBe('');
      expect(helpers.metaField(itemWith(STILL_PNG_XMP, '/x/a.png'), 'AudioInfo')).toBe('');
    });

    it('reads the attribute and self-closing spellings too', () => {
      const attr = `${XMP_HEAD.slice(0, -1)} premierePrivateProjectMetaData:Column.Intrinsic.VideoInfo="1920 x 1080 (1.0)">${XMP_TAIL}`;
      expect(helpers.metaField(itemWith(attr, '/x/a.mp4'), 'VideoInfo')).toBe('1920 x 1080 (1.0)');

      const empty = xmp('<premierePrivateProjectMetaData:Column.Intrinsic.VideoInfo/>');
      expect(helpers.metaField(itemWith(empty, '/x/a.mov'), 'VideoInfo')).toBe('');
    });

    it('does not read a longer field name as the shorter one', () => {
      // A hit that is only a prefix must keep searching rather than returning the
      // neighbour's value, or routing would flip on an unrelated field.
      const blob = xmp(field('VideoInfoExtra', 'not this'), field('VideoInfo', '1920 x 1080 (1.0)'));
      expect(helpers.metaField(itemWith(blob, '/x/a.mp4'), 'VideoInfo')).toBe('1920 x 1080 (1.0)');
    });

    it('survives a metadata read that throws', () => {
      const thrower = () => { throw new Error('getProjectMetadata is not available'); };
      expect(helpers.metaField(itemWith(thrower, '/x/a.mov'), 'VideoInfo')).toBe('');
    });
  });

  describe('__audioOnlyRouting', () => {
    let helpers: ReturnType<typeof preludeRouting>;

    beforeAll(async () => {
      helpers = preludeRouting(await emitAddToTimeline('seq', 'item', 0, 30, false));
    });

    it('routes an audio-only .mov to audio off its metadata, not its extension', () => {
      // The whole defect in one assertion: the extension says video, Premiere says audio.
      expect(helpers.routing(itemWith(AUDIO_ONLY_MOV_XMP, '/Lucid/DBS_E2_esLA_DUB.mov'))).toEqual({
        audioOnly: true, source: 'metadata',
      });
    });

    it('routes an audio-only .mp4 to audio as well', () => {
      const blob = xmp(field('MediaType', 'Audio'), field('AudioInfo', '48000 Hz - 24-bit - Stereo'));
      expect(helpers.routing(itemWith(blob, '/Lucid/stem.mp4'))).toEqual({ audioOnly: true, source: 'metadata' });
    });

    it('keeps a still on video even though it has no audio info', () => {
      expect(helpers.routing(itemWith(STILL_PNG_XMP, '/GFX/card.png'))).toEqual({
        audioOnly: false, source: 'metadata',
      });
    });

    it('keeps normal video on video', () => {
      expect(helpers.routing(itemWith(VIDEO_MP4_XMP, '/Masters/OV.mp4'))).toEqual({
        audioOnly: false, source: 'metadata',
      });
    });

    it('falls back to the extension when the metadata read throws', () => {
      const thrower = () => { throw new Error('no metadata'); };
      expect(helpers.routing(itemWith(thrower, '/stems/mix.wav'))).toEqual({ audioOnly: true, source: 'extension' });
      expect(helpers.routing(itemWith(thrower, '/Masters/OV.mp4'))).toEqual({ audioOnly: false, source: 'extension' });
    });

    it('falls back to the extension when the metadata is silent on both fields', () => {
      const blob = xmp(field('MediaType', 'Audio'));
      expect(helpers.routing(itemWith(blob, '/stems/mix.aiff'))).toEqual({ audioOnly: true, source: 'extension' });
    });

    it.each(['mka', 'opus', 'caf', 'w64', 'aifc', 'oga'])('knows .%s on the fallback path', (ext) => {
      const thrower = () => { throw new Error('no metadata'); };
      expect(helpers.routing(itemWith(thrower, `/stems/mix.${ext}`)).audioOnly).toBe(true);
    });
  });

  // --- the generated script, executed against a mock host ----------------

  interface FakeClip { nodeId: string; name: string; projectItem: unknown; start: { seconds: number }; end: { seconds: number }; duration: { seconds: number } }

  /**
   * A track whose overwriteClip only lands a clip when `accepts` says so. That is
   * the behavior being modelled: Premiere's videoTracks[n].overwriteClip with an
   * audio-only project item returns without placing anything and without raising.
   */
  const fakeTrack = (accepts: boolean, placements: string[], label: string) => {
    const clips: Record<string | number, unknown> = { numItems: 0 };
    const land = (projectItem: { nodeId: string }, time: number) => {
      const clip: FakeClip = {
        nodeId: `placed-${label}`,
        name: 'placed',
        projectItem,
        start: { seconds: time },
        end: { seconds: time + 5 },
        duration: { seconds: 5 },
      };
      clips[clips.numItems as number] = clip;
      clips.numItems = (clips.numItems as number) + 1;
    };
    return {
      clips,
      overwriteClip: (projectItem: { nodeId: string }, time: number) => {
        placements.push(`${label}:overwrite`);
        if (accepts) land(projectItem, time);
      },
      insertClip: (projectItem: { nodeId: string }, time: number) => {
        placements.push(`${label}:insert`);
        if (accepts) land(projectItem, time);
      },
    };
  };

  /** Runs the emitted add_to_timeline body against the mock host and returns its JSON. */
  const place = async (
    opts: {
      metadata: string | (() => never);
      mediaPath: string;
      trackKind?: 'video' | 'audio';
      videoAccepts?: boolean;
      audioAccepts?: boolean;
      linkAudio?: boolean;
      insertMode?: string;
      audioTrackCount?: number;
    },
  ): Promise<{ parsed: any; placements: string[] }> => {
    const placements: string[] = [];
    const item = itemWith(opts.metadata, opts.mediaPath);
    const videoTrack = fakeTrack(opts.videoAccepts ?? false, placements, 'V1');
    const audioTrack = fakeTrack(opts.audioAccepts ?? true, placements, 'A1');
    const audioTrackCount = opts.audioTrackCount ?? 1;
    const sequence = {
      videoTracks: { numTracks: 1, 0: videoTrack },
      audioTracks: audioTrackCount > 0 ? { numTracks: audioTrackCount, 0: audioTrack } : { numTracks: 0 },
    };

    const emittedScript = await emitAddToTimeline(
      'seq', 'item-1', 0, 30,
      opts.linkAudio ?? true, undefined, undefined, opts.insertMode ?? 'overwrite', opts.trackKind,
    );

    // The body only — never the prelude, which reassigns JSON.* (see preludeRouting).
    const marker = '(function(){\n';
    const cut = emittedScript.lastIndexOf(marker);
    expect(cut).toBeGreaterThan(-1);
    const body = emittedScript.slice(cut + marker.length, emittedScript.lastIndexOf('\n})();'));

    const helpers = preludeRouting(emittedScript);
    const run = new Function('__findSequence', '__findProjectItem', '__audioOnlyRouting', body);
    const parsed = JSON.parse(run(() => sequence, () => item, helpers.routing) as string);
    return { parsed, placements };
  };

  it('places an audio-only .mov on the audio track at the same index', async () => {
    const { parsed, placements } = await place({ metadata: AUDIO_ONLY_MOV_XMP, mediaPath: '/Lucid/DBS_E2_esLA_DUB.mov' });

    expect(parsed.success).toBe(true);
    expect(parsed.trackKind).toBe('audio');
    expect(parsed.trackKindSource).toBe('metadata');
    expect(parsed.retriedOnAudioTrack).toBe(false);
    // One attempt, on A1. The video track is never touched.
    expect(placements).toEqual(['A1:overwrite']);
  });

  it('places an audio-only .mp4 on the audio track', async () => {
    const blob = xmp(field('MediaType', 'Audio'), field('AudioInfo', '48000 Hz - 24-bit - Stereo'));
    const { parsed, placements } = await place({ metadata: blob, mediaPath: '/Lucid/stem.mp4' });

    expect(parsed.success).toBe(true);
    expect(parsed.trackKind).toBe('audio');
    expect(placements).toEqual(['A1:overwrite']);
  });

  it('keeps a still on the video track', async () => {
    const { parsed, placements } = await place({ metadata: STILL_PNG_XMP, mediaPath: '/GFX/card.png', videoAccepts: true });

    expect(parsed.success).toBe(true);
    expect(parsed.trackKind).toBe('video');
    expect(parsed.trackKindSource).toBe('metadata');
    expect(placements).toEqual(['V1:overwrite']);
  });

  it('keeps normal video on the video track', async () => {
    const { parsed, placements } = await place({ metadata: VIDEO_MP4_XMP, mediaPath: '/Masters/OV.mp4', videoAccepts: true });

    expect(parsed.success).toBe(true);
    expect(parsed.trackKind).toBe('video');
    expect(parsed.trackKindSource).toBe('metadata');
    // A confirmed placement must never be retried anywhere: that is what keeps
    // existing video safe from a second overwrite.
    expect(placements).toEqual(['V1:overwrite']);
    expect(parsed.retriedOnAudioTrack).toBe(false);
  });

  describe('an explicit trackKind', () => {
    it('is obeyed against the metadata', async () => {
      const { parsed, placements } = await place({
        metadata: VIDEO_MP4_XMP, mediaPath: '/Masters/OV.mp4', trackKind: 'audio',
      });

      expect(parsed.success).toBe(true);
      expect(parsed.trackKind).toBe('audio');
      expect(parsed.trackKindSource).toBe('explicit');
      expect(placements).toEqual(['A1:overwrite']);
    });

    it('is never second-guessed by the audio retry', async () => {
      // trackKind "video" on audio-only media places nothing. That is the caller's
      // instruction, so it fails rather than being quietly rerouted.
      const { parsed, placements } = await place({
        metadata: AUDIO_ONLY_MOV_XMP, mediaPath: '/Lucid/DBS_E2_esLA_DUB.mov', trackKind: 'video',
      });

      expect(parsed.success).toBe(false);
      expect(parsed.error).toContain('Placement could not be confirmed');
      expect(parsed.error).not.toContain('retry');
      expect(parsed.trackKindSource).toBe('explicit');
      expect(parsed.audioRetryAttempted).toBe(false);
      expect(placements).toEqual(['V1:overwrite']);
    });

    it('reaches the bridge from the tool layer', async () => {
      let received: unknown = 'NOT PASSED';
      const fake = {
        addToTimeline: async (...args: unknown[]) => { received = args[8]; return { success: true }; },
        executeScript: async () => ({ success: true }),
      };
      const tools = new PremiereProTools(fake as never);

      const result = await tools.executeTool('add_to_timeline', {
        sequenceId: 'S', projectItemId: 'P', trackIndex: 0, time: 1, trackKind: 'audio',
      });

      expect(received).toBe('audio');
      expect(result.requestedTrackKind).toBe('audio');
    });

    it('is absent, not invented, when the caller leaves it off', async () => {
      let received: unknown = 'NOT PASSED';
      const fake = {
        addToTimeline: async (...args: unknown[]) => { received = args[8]; return { success: true }; },
        executeScript: async () => ({ success: true }),
      };
      const tools = new PremiereProTools(fake as never);

      await tools.executeTool('add_to_timeline', {
        sequenceId: 'S', projectItemId: 'P', trackIndex: 0, time: 1,
      });

      expect(received).toBeUndefined();
    });
  });

  describe('the audio retry', () => {
    const noMetadata = () => { throw new Error('getProjectMetadata unavailable'); };

    it('recovers an audio-only .mov the extension fallback got wrong', async () => {
      // Metadata unreadable, extension says .mov, so the inference says video and
      // the placement lands nothing. This is the exact live signature.
      const { parsed, placements } = await place({ metadata: noMetadata, mediaPath: '/Lucid/DBS_E2_esLA_DUB.mov' });

      expect(parsed.success).toBe(true);
      expect(parsed.trackKind).toBe('audio');
      expect(parsed.inferredTrackKind).toBe('video');
      expect(parsed.trackKindSource).toBe('audio-retry');
      expect(parsed.retriedOnAudioTrack).toBe(true);
      expect(placements).toEqual(['V1:overwrite', 'A1:overwrite']);
    });

    it('retries once, not repeatedly, and reports the failure when audio places nothing either', async () => {
      const { parsed, placements } = await place({
        metadata: noMetadata, mediaPath: '/Lucid/DBS_E2_esLA_DUB.mov', audioAccepts: false,
      });

      expect(parsed.success).toBe(false);
      expect(parsed.error).toContain('A retry on audioTracks[0] placed nothing either.');
      expect(parsed.audioRetryAttempted).toBe(true);
      expect(placements).toEqual(['V1:overwrite', 'A1:overwrite']);
    });

    it('does not override a positive metadata read', async () => {
      // Premiere reported VideoInfo for this item, so it genuinely has video and the
      // video track simply refused it. Rerouting to audio would second-guess a
      // measurement — and an AV item placed on an audio track also lays its video on
      // V1, which is the destructive direction.
      const { parsed, placements } = await place({ metadata: VIDEO_MP4_XMP, mediaPath: '/Masters/OV.mp4' });

      expect(parsed.success).toBe(false);
      expect(parsed.trackKindSource).toBe('metadata');
      expect(parsed.audioRetryAttempted).toBe(false);
      expect(placements).toEqual(['V1:overwrite']);
    });

    it('says so rather than retrying when there is no audio track at that index', async () => {
      const { parsed, placements } = await place({
        metadata: noMetadata, mediaPath: '/Lucid/DBS_E2_esLA_DUB.mov', audioTrackCount: 0,
      });

      expect(parsed.success).toBe(false);
      expect(parsed.error).toContain('A retry on audioTracks[0] was not possible.');
      expect(parsed.audioRetryAttempted).toBe(false);
      expect(placements).toEqual(['V1:overwrite']);
    });

    it('uses insert, not overwrite, when insert was asked for', async () => {
      // Falling back to overwrite on the retry would delete the audio the caller
      // was trying to shift — the destructive direction, same as the primary path.
      const { parsed, placements } = await place({
        metadata: noMetadata, mediaPath: '/Lucid/DBS_E2_esLA_DUB.mov', insertMode: 'insert',
      });

      expect(parsed.success).toBe(true);
      expect(placements).toEqual(['V1:insert', 'A1:insert']);
    });

    it('is gated on nothing having been unlinked', async () => {
      // The guard is in the emitted script, not just in this harness: an audio
      // removal that has already happened must block the retry, so moving the
      // linkAudio sweep above the retry can never make it compound a removal.
      const script = await emitAddToTimeline('seq', 'item', 0, 30, false);
      const retry = script.indexOf('audioRetryEligible && unlinkedAudioRemoved === 0');

      expect(retry).toBeGreaterThan(-1);
      expect(script).toContain('var unlinkedAudioRemoved = 0;');
      expect(script.indexOf('var unlinkedAudioRemoved = 0;')).toBeLessThan(retry);
    });
  });

  describe('the batch path routes each clip the same way', () => {
    /**
     * add_to_timeline_batch carried the identical defect, once per clip: it tested
     * the file extension and so sent an audio-only .mov to a video track, where
     * overwriteClip places nothing. Same fix, applied inside the loop — including
     * the per-clip override and the one-shot audio retry.
     */
    type BatchClip = {
      id: string;
      metadata: string | (() => never);
      mediaPath: string;
      trackIndex?: number;
      time?: number;
      trackKind?: 'video' | 'audio';
      linkAudio?: boolean;
    };

    /** Runs the emitted add_to_timeline_batch body against the mock host. */
    const placeBatch = async (
      clips: BatchClip[],
      opts: { videoAccepts?: boolean; audioAccepts?: boolean; audioTrackCount?: number } = {},
    ): Promise<{ parsed: any; placements: string[] }> => {
      const placements: string[] = [];
      // Distinct nodeIds: the identity check matches on nodeId AND time, so sharing
      // one id across clips could let a row confirm itself against another's clip.
      const items = new Map(
        clips.map(c => [c.id, { ...itemWith(c.metadata, c.mediaPath), nodeId: c.id }]),
      );
      const videoTrack = fakeTrack(opts.videoAccepts ?? false, placements, 'V1');
      const audioTrack = fakeTrack(opts.audioAccepts ?? true, placements, 'A1');
      const audioTrackCount = opts.audioTrackCount ?? 1;
      const sequence = {
        videoTracks: { numTracks: 1, 0: videoTrack },
        audioTracks: audioTrackCount > 0 ? { numTracks: audioTrackCount, 0: audioTrack } : { numTracks: 0 },
      };

      const emittedScript = await emitAddToTimelineBatch('seq', clips.map((c, i) => ({
        projectItemId: c.id,
        trackIndex: c.trackIndex ?? 0,
        time: c.time ?? i * 30,
        linkAudio: c.linkAudio,
        trackKind: c.trackKind,
      })));

      // The body only — never the prelude, which reassigns JSON.* (see preludeRouting).
      const marker = '(function(){\n';
      const cut = emittedScript.lastIndexOf(marker);
      expect(cut).toBeGreaterThan(-1);
      const body = emittedScript.slice(cut + marker.length, emittedScript.lastIndexOf('\n})();'));

      const helpers = preludeRouting(emittedScript);
      const run = new Function('__findSequence', '__findProjectItem', '__audioOnlyRouting', body);
      const parsed = JSON.parse(
        run(() => sequence, (id: string) => items.get(id) ?? null, helpers.routing) as string,
      );
      return { parsed, placements };
    };

    const stem: BatchClip = { id: 'stem', metadata: AUDIO_ONLY_MOV_XMP, mediaPath: '/Lucid/DBS_E2_esLA_DUB.mov' };

    it('no longer decides by extension at all', async () => {
      const script = await emitAddToTimelineBatch('seq', [{ projectItemId: 'pi-1', trackIndex: 0, time: 0 }]);

      // The loop's own regex is gone; routing goes through the shared helper, so the
      // batch and single paths cannot drift apart again. (The widened list still
      // appears in the prelude, which is why the OLD narrow list is what is pinned.)
      expect(script).not.toContain('(mp3|wav|aif|aiff|m4a|aac|flac|ogg|wma)');
      expect(script).toContain('__audioOnlyRouting(projectItem)');
    });

    it('places an audio-only .mov on the audio track at the same index', async () => {
      const { parsed, placements } = await placeBatch([stem]);

      expect(parsed.success).toBe(true);
      expect(parsed.status).toBe('success');
      expect(parsed.results[0].trackKind).toBe('audio');
      expect(parsed.results[0].trackKindSource).toBe('metadata');
      expect(parsed.results[0].retriedOnAudioTrack).toBe(false);
      // One attempt, on A1. The video track is never touched.
      expect(placements).toEqual(['A1:overwrite']);
    });

    it('routes a mixed batch per clip, not per batch', async () => {
      const { parsed, placements } = await placeBatch(
        [
          { id: 'ov', metadata: VIDEO_MP4_XMP, mediaPath: '/Masters/OV.mp4' },
          stem,
          { id: 'card', metadata: STILL_PNG_XMP, mediaPath: '/GFX/card.png' },
        ],
        { videoAccepts: true },
      );

      expect(parsed.success).toBe(true);
      expect(parsed.placed).toBe(3);
      expect(parsed.results.map((r: any) => r.trackKind)).toEqual(['video', 'audio', 'video']);
      expect(placements).toEqual(['V1:overwrite', 'A1:overwrite', 'V1:overwrite']);
    });

    it('obeys a per-clip trackKind with no inference', async () => {
      const { parsed, placements } = await placeBatch([
        { id: 'ov', metadata: VIDEO_MP4_XMP, mediaPath: '/Masters/OV.mp4', trackKind: 'audio' },
      ]);

      expect(parsed.success).toBe(true);
      expect(parsed.results[0].trackKind).toBe('audio');
      expect(parsed.results[0].trackKindSource).toBe('explicit');
      expect(placements).toEqual(['A1:overwrite']);
    });

    it('falls back to the extension only when the metadata read fails', async () => {
      const noMetadata = () => { throw new Error('getProjectMetadata unavailable'); };
      const { parsed, placements } = await placeBatch([
        { id: 'wav', metadata: noMetadata, mediaPath: '/Lucid/stem.wav' },
      ]);

      expect(parsed.success).toBe(true);
      expect(parsed.results[0].trackKind).toBe('audio');
      expect(parsed.results[0].trackKindSource).toBe('extension');
      expect(placements).toEqual(['A1:overwrite']);
    });

    it('retries an extension guess that landed nothing', async () => {
      const noMetadata = () => { throw new Error('getProjectMetadata unavailable'); };
      const { parsed, placements } = await placeBatch([
        { id: 'stem', metadata: noMetadata, mediaPath: '/Lucid/DBS_E2_esLA_DUB.mov' },
      ]);

      expect(parsed.success).toBe(true);
      expect(parsed.results[0].trackKind).toBe('audio');
      expect(parsed.results[0].inferredTrackKind).toBe('video');
      expect(parsed.results[0].trackKindSource).toBe('audio-retry');
      expect(parsed.results[0].retriedOnAudioTrack).toBe(true);
      expect(placements).toEqual(['V1:overwrite', 'A1:overwrite']);
    });

    it('does not override a positive metadata read', async () => {
      // Premiere reported VideoInfo for this item, so the video track simply refused
      // it. An AV item placed on an audio track also lays its video on V1, which is
      // the destructive direction — so this row fails rather than being rerouted.
      const { parsed, placements } = await placeBatch([
        { id: 'ov', metadata: VIDEO_MP4_XMP, mediaPath: '/Masters/OV.mp4' },
      ]);

      expect(parsed.success).toBe(false);
      expect(parsed.status).toBe('failure');
      expect(parsed.results[0].trackKindSource).toBe('metadata');
      expect(parsed.results[0].retriedOnAudioTrack).toBe(false);
      expect(parsed.results[0].audioRetryAttempted).toBe(false);
      expect(parsed.results[0].error).toContain('Placement could not be confirmed');
      expect(placements).toEqual(['V1:overwrite']);
    });

    it('lets one unroutable clip fail without sinking the rest', async () => {
      const { parsed } = await placeBatch([
        stem,
        { id: 'ov', metadata: VIDEO_MP4_XMP, mediaPath: '/Masters/OV.mp4' },
      ]);

      expect(parsed.status).toBe('partial');
      expect(parsed.placed).toBe(1);
      expect(parsed.failed).toBe(1);
      expect(parsed.results[0].success).toBe(true);
      expect(parsed.results[1].success).toBe(false);
    });

    it('reports no audio removed on a row that placed nothing', async () => {
      // The failure message says so, and the row must carry the number that backs
      // the claim — it is also what gates the retry.
      const { parsed } = await placeBatch([
        { id: 'ov', metadata: VIDEO_MP4_XMP, mediaPath: '/Masters/OV.mp4', linkAudio: false },
      ]);

      expect(parsed.results[0].unlinkedAudioRemoved).toBe(0);
      expect(parsed.results[0].error).toContain('No linked audio was removed.');
    });

    it('never guesses at the last clip on the track', async () => {
      const script = await emitAddToTimelineBatch('seq', [{ projectItemId: 'pi-1', trackIndex: 0, time: 0 }]);

      expect(script).not.toMatch(/placedClip\s*=\s*track\.clips\[/);
      expect(script).not.toContain('track.clips[track.clips.numItems - 1]');
    });

    it('gates the retry on nothing having been unlinked', async () => {
      // The guard is in the emitted script, not just in this harness: an audio
      // removal that has already happened must block the retry, so moving the
      // linkAudio sweep above the retry can never make it compound a removal.
      const script = await emitAddToTimelineBatch('seq', [{ projectItemId: 'pi-1', trackIndex: 0, time: 0 }]);
      const retry = script.indexOf('audioRetryEligible && r.unlinkedAudioRemoved === 0');

      expect(retry).toBeGreaterThan(-1);
      expect(script.indexOf('r.unlinkedAudioRemoved = 0;')).toBeLessThan(retry);
    });
  });
});
