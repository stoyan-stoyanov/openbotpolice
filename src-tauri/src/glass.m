#import <AppKit/AppKit.h>

// The toolbar's search field and the sidebar button as AppKit draws them on macOS 26 and later:
// Liquid Glass. They sit over the web view where the interface lays them out, and pass what the
// user does back to it. Behind the web view, an opaque backdrop in the content's colour: the page
// repaints after AppKit resizes the window, and until it has, the window's own glass would show
// through the strip it hasn't drawn. Everything here runs on the main thread.
//
// The search field is a plain text field with the magnifier and the clear button beside it, each
// placed here: an NSSearchField without its own bezel edits its text in a different place from
// where it draws it, under the magnifier.

typedef void (*TextCallback)(const char *);
typedef void (*Callback)(void);

// Where the interface wants a part, in its own pixels from the window's top left.
typedef struct {
    double x, y, width, height;
} SensorGlassRect;

// Everything the interface lays out, at once. `Layout` in glass.rs is the same: keep both in step,
// with the same fields in the same order. The asserts here and there check the size and where the
// flags start.
typedef struct {
    SensorGlassRect search;  // the search field, if showSearch
    SensorGlassRect toggle;  // the sidebar button, if showToggle
    double backdropX;        // where the content starts from the left, if showBackdrop
    double content[3];       // the content's colour: sRGB, 0 to 1
    double sidebar[4];       // the sidebar's tint left of it: sRGB and alpha, 0 to 1
    bool showSearch;
    bool showToggle;
    bool showBackdrop;
    bool sidebarOpen;
} SensorGlassLayout;
_Static_assert(sizeof(SensorGlassLayout) == 136, "glass.rs's Layout is 136 bytes");
_Static_assert(offsetof(SensorGlassLayout, showSearch) == 128, "glass.rs's flags start at 128");
static TextCallback searched;
static Callback toggled, submitted;

static NSView *container;
// NSGlassEffectView, looked up at run time: `@available` needs a runtime library Rust doesn't link.
static NSView *searchGlass;
static NSTextField *searchField;
static NSImageView *magnifier;
static NSButton *clearButton;
static NSButton *toggleButton;
static NSView *backdrop;
static NSView *sidebarBackdrop;
static NSView *webView;

// What the field holds now, to the page, with the clear button shown only when there's text.
static void report(void) {
    clearButton.hidden = searchField.stringValue.length == 0;
    if (searched) searched(searchField.stringValue.UTF8String);
}

@interface SensorGlass : NSObject <NSTextFieldDelegate>
@end
@implementation SensorGlass
- (void)controlTextDidChange:(NSNotification *)notification {
    report();
}
- (BOOL)control:(NSControl *)control textView:(NSTextView *)view doCommandBySelector:(SEL)command {
    if (command == @selector(insertNewline:)) {
        if (submitted) submitted();
        return YES;
    }
    if (command == @selector(cancelOperation:)) {
        searchField.stringValue = @"";
        report();
        [searchField.window makeFirstResponder:nil];
        return YES;
    }
    return NO;
}
- (void)clear:(id)sender {
    searchField.stringValue = @"";
    report();
    [searchField.window makeFirstResponder:searchField];
}
- (void)toggle:(id)sender {
    if (toggled) toggled();
}
@end

static SensorGlass *target;

// Inside the glass, left to right: the magnifier, the text, the clear button; each centred
// vertically. The content view isn't flipped, so centring is the same from either edge.
static void arrange(CGFloat width, CGFloat height) {
    const CGFloat icon = 16, inset = 11, gap = 6;
    magnifier.frame = NSMakeRect(inset, (height - icon) / 2, icon, icon);
    clearButton.frame = NSMakeRect(width - inset - icon, (height - icon) / 2, icon, icon);
    CGFloat text = searchField.intrinsicContentSize.height;
    CGFloat left = inset + icon + gap;
    searchField.frame = NSMakeRect(left, (height - text) / 2, MAX(width - left - gap - icon - inset, 0), text);
}

// The glass's content: its parts arranged whenever the glass sizes it, and a click on it, or on the
// magnifier, which passes clicks on, goes to the field.
@interface SensorSearchContent : NSView
@end
@implementation SensorSearchContent
- (void)setFrameSize:(NSSize)size {
    [super setFrameSize:size];
    arrange(size.width, size.height);
}
- (void)mouseDown:(NSEvent *)event {
    [searchField.window makeFirstResponder:searchField];
}
@end

static NSView *findWebView(NSView *view) {
    if ([view isKindOfClass:NSClassFromString(@"WKWebView")]) return view;
    for (NSView *child in view.subviews) {
        NSView *found = findWebView(child);
        if (found) return found;
    }
    return nil;
}

// The backdrop, just under the web view, in whatever view holds it. Returns whether the glass
// controls are there too: macOS 26 and later.
bool sensor_glass_install(void *window, TextCallback onSearch, Callback onToggle, Callback onSubmit) {
    Class glass = NSClassFromString(@"NSGlassEffectView");
    if (container) return searchGlass != nil;
    NSWindow *nsWindow = (__bridge NSWindow *)window;
    container = nsWindow.contentView;
    webView = findWebView(container);
    if (webView.superview) {
        backdrop = [NSView new];
        sidebarBackdrop = [NSView new];
        for (NSView *view in @[ sidebarBackdrop, backdrop ]) {
            view.wantsLayer = YES;
            view.hidden = YES;
            [webView.superview addSubview:view positioned:NSWindowBelow relativeTo:webView];
        }
    }
    if (!glass) return false;
    searched = onSearch;
    toggled = onToggle;
    submitted = onSubmit;
    target = [SensorGlass new];

    searchField = [NSTextField new];
    searchField.placeholderString = @"Search";
    searchField.bezeled = NO;
    searchField.bordered = NO;
    searchField.drawsBackground = NO;
    searchField.editable = YES;
    searchField.selectable = YES;
    searchField.focusRingType = NSFocusRingTypeNone;
    searchField.font = [NSFont systemFontOfSize:14];
    searchField.usesSingleLineMode = YES;
    searchField.cell.scrollable = YES;
    searchField.cell.wraps = NO;
    searchField.lineBreakMode = NSLineBreakByClipping;
    searchField.delegate = target;
    searchField.accessibilityLabel = @"Search projects, sessions and issues";
    searchField.accessibilitySubrole = NSAccessibilitySearchFieldSubrole;

    NSImageSymbolConfiguration *small = [NSImageSymbolConfiguration configurationWithPointSize:13 weight:NSFontWeightMedium];
    magnifier = [NSImageView imageViewWithImage:[[NSImage imageWithSystemSymbolName:@"magnifyingglass" accessibilityDescription:nil] imageWithSymbolConfiguration:small]];
    magnifier.contentTintColor = NSColor.secondaryLabelColor;

    clearButton = [NSButton buttonWithImage:[[NSImage imageWithSystemSymbolName:@"xmark.circle.fill" accessibilityDescription:@"Clear search"] imageWithSymbolConfiguration:small] target:target action:@selector(clear:)];
    clearButton.bordered = NO;
    clearButton.contentTintColor = NSColor.tertiaryLabelColor;
    clearButton.hidden = YES;

    NSView *content = [SensorSearchContent new];
    [content addSubview:magnifier];
    [content addSubview:searchField];
    [content addSubview:clearButton];
    searchGlass = [glass new];
    [searchGlass setValue:content forKey:@"contentView"];
    searchGlass.hidden = YES;
    [container addSubview:searchGlass positioned:NSWindowAbove relativeTo:nil];

    toggleButton = [NSButton buttonWithImage:[NSImage imageWithSystemSymbolName:@"sidebar.left" accessibilityDescription:@"Sidebar"] target:target action:@selector(toggle:)];
    toggleButton.bezelStyle = (NSBezelStyle)16;  // NSBezelStyleGlass
    if ([toggleButton respondsToSelector:NSSelectorFromString(@"setBorderShape:")])
        [toggleButton setValue:@3 forKey:@"borderShape"];  // NSControlBorderShapeCircle
    toggleButton.controlSize = NSControlSizeLarge;
    toggleButton.hidden = YES;
    [container addSubview:toggleButton positioned:NSWindowAbove relativeTo:nil];
    return true;
}

// A rectangle the interface measured, from the top left, as the container's own coordinates. The
// mask keeps it on the edge it's near while the window resizes, before the interface moves it.
static void place(NSView *view, SensorGlassRect rect, BOOL right) {
    CGFloat top = container.isFlipped ? rect.y : NSHeight(container.bounds) - rect.y - rect.height;
    view.frame = NSMakeRect(rect.x, top, rect.width, rect.height);
    NSAutoresizingMaskOptions vertical = container.isFlipped ? NSViewMaxYMargin : NSViewMinYMargin;
    view.autoresizingMask = vertical | (right ? NSViewMinXMargin : NSViewMaxXMargin);
}

void sensor_glass_layout(const SensorGlassLayout *layout) {
    if (!container) return;
    // The content's colour from its left edge to the web view's right, and the sidebar's tint
    // left of it, the full height: they grow and shrink with the window as AppKit resizes it,
    // before the page catches up.
    double bx = layout->backdropX;
    const double *content = layout->content, *sidebar = layout->sidebar;
    backdrop.hidden = !layout->showBackdrop;
    sidebarBackdrop.hidden = !layout->showBackdrop || bx <= 0;
    if (layout->showBackdrop && webView) {
        NSRect web = webView.frame;
        backdrop.frame = NSMakeRect(NSMinX(web) + bx, NSMinY(web), MAX(NSWidth(web) - bx, 0), NSHeight(web));
        backdrop.autoresizingMask = NSViewWidthSizable | NSViewHeightSizable;
        backdrop.layer.backgroundColor = [NSColor colorWithSRGBRed:content[0] green:content[1] blue:content[2] alpha:1].CGColor;
        sidebarBackdrop.frame = NSMakeRect(NSMinX(web), NSMinY(web), MAX(bx, 0), NSHeight(web));
        sidebarBackdrop.autoresizingMask = NSViewHeightSizable | NSViewMaxXMargin;
        sidebarBackdrop.layer.backgroundColor = [NSColor colorWithSRGBRed:sidebar[0] green:sidebar[1] blue:sidebar[2] alpha:sidebar[3]].CGColor;
    }
    if (!searchGlass) return;
    searchGlass.hidden = !layout->showSearch;
    if (layout->showSearch) {
        place(searchGlass, layout->search, YES);
        [searchGlass setValue:@(layout->search.height / 2) forKey:@"cornerRadius"];
    }
    toggleButton.hidden = !layout->showToggle;
    if (layout->showToggle) place(toggleButton, layout->toggle, NO);
    toggleButton.toolTip = layout->sidebarOpen ? @"Hide sidebar (⌃⌘S)" : @"Show sidebar (⌃⌘S)";
    toggleButton.accessibilityLabel = layout->sidebarOpen ? @"Hide sidebar" : @"Show sidebar";
}

void sensor_glass_focus_search(void) {
    if (!searchField || searchGlass.hidden) return;
    [searchField.window makeFirstResponder:searchField];
    [searchField selectText:nil];
}

// The page's search, shown in the field: cleared when a result opens, say.
void sensor_glass_set_search(const char *text) {
    if (!searchField) return;
    NSString *value = [NSString stringWithUTF8String:text] ?: @"";
    if (![searchField.stringValue isEqualToString:value]) searchField.stringValue = value;
    clearButton.hidden = value.length == 0;
    if (!value.length && searchField.currentEditor) [searchField.window makeFirstResponder:nil];
}
