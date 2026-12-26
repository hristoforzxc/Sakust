import java.nio.file.Path;
import java.util.Arrays;
import java.util.concurrent.*;
import sakust.bindings.SakustMessages;

public final class Host {
    static void check(boolean ok) { if (!ok) throw new AssertionError(); }

    static void failure(Runnable work, int status, String message) {
        try { work.run(); throw new AssertionError("expected failure"); }
        catch (SakustMessages.CallException e) {
            if (e.status != status || !e.getMessage().contains(message)) throw new AssertionError(e);
        }
    }

    static void invalid(Runnable work, String type) {
        try { work.run(); throw new AssertionError("expected range check for " + type); }
        catch (IllegalArgumentException e) { check(e.getMessage().contains(type)); }
    }

    public static void main(String[] args) throws Exception {
        var m = new SakustMessages(Path.of(args[0]));
        try (m) {
            check(m.add(Long.MIN_VALUE, 1) == Long.MIN_VALUE + 1);
            m.ping();
            check(m.echo_u8(255) == 255 && m.echo_i8(-128) == -128);
            check(m.echo_u16(65535) == 65535 && m.echo_i16(-32768) == -32768);
            check(m.echo_i32(Integer.MIN_VALUE) == Integer.MIN_VALUE);
            check(m.echo_u32(4294967295L) == 4294967295L);
            invalid(() -> m.echo_u8(256), "U8");
            invalid(() -> m.echo_u8(-1), "U8");
            invalid(() -> m.echo_i8(128), "I8");
            invalid(() -> m.echo_i8(-129), "I8");
            invalid(() -> m.echo_u16(65536), "U16");
            invalid(() -> m.echo_u16(-1), "U16");
            invalid(() -> m.echo_i16(-32769), "I16");
            invalid(() -> m.echo_i16(32768), "I16");
            invalid(() -> m.echo_u32(-1), "U32");
            invalid(() -> m.echo_u32(4294967296L), "U32");
            failure(() -> m.adjust(4294967295L, 1, true), 2, "U32");
            failure(() -> m.adjust(1, -1, false), 3, "rejected");
            check(m.adjust(4294967295L, -32768, true) == 4294934527L);
            check(m.enabled() && m.ratio(9.0, 2) == 4.5);
            check(Arrays.equals(m.raw(new byte[]{0, -1, 0}), new byte[]{-1, 0}));
            check(m.raw(new byte[]{0}).length == 0);
            check(m.find(new byte[]{-1, 0, 3}, new byte[]{0}) == 1);
            check(m.find(new byte[0], new byte[0]) == 0);
            check(m.message("Привет 👋", false).equals("Привет 👋"));
            failure(() -> m.add(Long.MAX_VALUE, 1), 2, "overflow");
            failure(() -> m.message("\0", false), 1, "UTF-8");
            failure(() -> m.message("", true), 3, "пустая строка");
            failure(() -> m.ratio(1.0, 0), 2, "деление на ноль");
            failure(() -> m.fail(""), 3, "");
            failure(() -> m.fail("🚆".repeat(1024)), 3, "🚆".repeat(255));
            failure(() -> m.raw(new byte[0]), 2, "out of bounds");
            try { m.message("\ud800", false); throw new AssertionError(); }
            catch (IllegalArgumentException e) { check(e.getMessage().contains("UTF-16")); }
            for (var pool : new ExecutorService[]{Executors.newFixedThreadPool(8),
                                                  Executors.newVirtualThreadPerTaskExecutor()}) {
                try (pool) {
                    var jobs = new java.util.ArrayList<Future<?>>();
                    for (int i=0; i<64; i++) {
                        String base = i + " 📲 ";
                        jobs.add(pool.submit(() -> {
                            for (int j=0; j<120; j++) {
                                String value = base + j;
                                failure(() -> m.fail(value), 3, value);
                                check(m.message(value, true).equals("Привет, " + value + "!"));
                            }
                        }));
                    }
                    for (var job : jobs) job.get();
                }
            }
        }
        m.close();
        try { m.ping(); throw new AssertionError("used closed library"); }
        catch (IllegalStateException e) { check(e.getMessage().contains("closed")); }
        try (var loaded = new SakustMessages(Path.of(args[0]))) { check(loaded.add(3, 4) == 7); }
    }
}
